-- 0010 · Phase 2 sources: macro first releases, court dockets, Form 4, expectation revision chain
-- (DP 2.19-2.21; DC §3.3-§3.4; D-15; AC-46, AC-47, AC-48; contract-0.7.6, append-only; OQ-67).
-- The four entities were defined in the contract since 0.4 but schema-only; they become tables here. New:
-- milestone_candidates — milestones proposed from docket entries, written to event_milestones only when a reviewer
-- accepts them (AC-47 "需人工确认").

create type docket_entry_type as enum ('complaint', 'motion', 'order', 'opinion', 'judgment', 'verdict', 'appeal_notice', 'settlement', 'other');
create type accounting_basis as enum ('gaap', 'non_gaap', 'company_defined');
create type expectation_type as enum ('company_guidance', 'analyst_consensus', 'other_public');
create type milestone_candidate_status as enum ('pending_review', 'accepted', 'rejected');

-- Every vintage of every observation is its own row; a revision never replaces the first release (DC §3.3).
create table macro_releases (
  release_id text primary key,
  series_id text not null,
  reference_period text not null,
  vintage_date date not null,
  value numeric not null,
  is_first_release boolean not null,
  release_at timestamptz not null,
  consensus_value numeric,
  source_id text not null references data_sources,
  available_at timestamptz not null,
  unique (series_id, reference_period, vintage_date),
  check (available_at >= release_at)
);
create unique index macro_one_first_release on macro_releases (series_id, reference_period) where is_first_release;
create index macro_by_series on macro_releases (series_id, available_at);

create table insider_transactions (
  txn_id text primary key,
  security_id text not null references securities,
  insider_name text not null,
  insider_role text not null,
  transaction_code text not null,
  is_10b5_1 boolean,
  shares numeric not null check (shares >= 0),
  price numeric check (price >= 0),
  transaction_date date not null,
  filed_at timestamptz not null,
  accession_no text not null,
  available_at timestamptz not null,
  check (available_at >= filed_at)
);
create index insider_by_security on insider_transactions (security_id, available_at);

create table docket_entries (
  docket_entry_id text primary key,
  event_id text references events,
  court text not null,
  case_number text not null,
  entry_no int not null check (entry_no >= 0),
  entry_type docket_entry_type not null,
  filed_at timestamptz not null,
  entered_at timestamptz,
  title text not null,
  doc_version_id text references source_document_versions,
  source_id text not null references data_sources,
  available_at timestamptz not null,
  unique (court, case_number, entry_no)
);

create table expectation_snapshots (
  exp_id text primary key,
  company_id text not null references companies,
  metric text not null,
  fiscal_period text not null,
  value numeric,
  range_low numeric,
  range_high numeric,
  unit text not null,
  accounting_basis accounting_basis not null,
  expectation_type expectation_type not null,
  snapshot_as_of timestamptz not null,
  snapshot_precision time_precision not null,
  available_at timestamptz not null,
  source_id text not null references data_sources,
  revision_of_exp_id text references expectation_snapshots,
  check (value is not null or (range_low is not null and range_high is not null)),
  check (range_low is null or range_high is null or range_low <= range_high),
  check (revision_of_exp_id is null or revision_of_exp_id <> exp_id)
);
create unique index expectation_one_successor on expectation_snapshots (revision_of_exp_id) where revision_of_exp_id is not null;
create index expectation_by_key on expectation_snapshots (company_id, metric, fiscal_period, available_at);

create table milestone_candidates (
  candidate_id text primary key check (candidate_id ~ '^mcand_'),
  docket_entry_id text not null references docket_entries,
  event_id text references events,
  milestone_type milestone_type not null,
  proposed_at timestamptz not null,
  status milestone_candidate_status not null,
  reason text not null,
  reviewed_by text,
  reviewed_at timestamptz,
  review_note text,
  milestone_id text references event_milestones,
  created_at timestamptz not null,
  unique (docket_entry_id, milestone_type),
  check ((status = 'pending_review') = (reviewed_at is null)),
  check ((reviewed_by is null) = (reviewed_at is null)),
  check (status <> 'accepted' or milestone_id is not null)
);

create trigger macro_releases_append_only before update or delete on macro_releases
  for each row execute function forbid_mutation();
create trigger insider_transactions_append_only before update or delete on insider_transactions
  for each row execute function forbid_mutation();
create trigger docket_entries_append_only before update or delete on docket_entries
  for each row execute function forbid_mutation();
create trigger expectation_snapshots_append_only before update or delete on expectation_snapshots
  for each row execute function forbid_mutation();

alter table macro_releases enable row level security;
alter table insider_transactions enable row level security;
alter table docket_entries enable row level security;
alter table expectation_snapshots enable row level security;
alter table milestone_candidates enable row level security;
do $$
declare t text;
begin
  foreach t in array array['macro_releases', 'insider_transactions', 'docket_entries', 'expectation_snapshots',
      'milestone_candidates'] loop
    execute format('grant select on public.%I to authenticated', t);
    execute format('create policy %I on public.%I for select to authenticated using (app_has_role(''researcher''))',
                   t || '_read_researcher', t);
  end loop;
end $$;

-- AC-47: a reviewer accepts (-> an occurred event_milestones row, the docket document attached as court evidence)
-- or rejects a candidate. Decided candidates cannot be decided again.
create or replace function review_milestone_candidate(p_candidate_id text, p_decision text, p_event_id text default null,
                                                      p_note text default null) returns text
language plpgsql security definer set search_path = public as $$
declare c milestone_candidates; d docket_entries; ev text; mid text; eid text;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_decision not in ('accepted', 'rejected') then raise exception 'decision must be accepted or rejected' using errcode = '22023'; end if;
  select * into c from milestone_candidates where candidate_id = p_candidate_id for update;
  if not found then raise exception 'unknown candidate %', p_candidate_id using errcode = '22023'; end if;
  if c.status <> 'pending_review' then raise exception 'candidate already %', c.status using errcode = '22023'; end if;
  if p_decision = 'rejected' then
    if coalesce(length(trim(p_note)), 0) = 0 then raise exception 'a rejection needs a note' using errcode = '22023'; end if;
    update milestone_candidates set status = 'rejected', reviewed_by = app_user_id(), reviewed_at = now(),
           review_note = p_note where candidate_id = p_candidate_id;
    return null;
  end if;
  ev := coalesce(p_event_id, c.event_id);
  if ev is null then raise exception 'accepting needs an event_id' using errcode = '22023'; end if;
  select * into d from docket_entries where docket_entry_id = c.docket_entry_id;
  if d.doc_version_id is not null then
    insert into event_evidence (evidence_id, event_id, doc_version_id, claim, claimant, span, verification_status,
                                available_at, visibility, independent_origin_key)
    values ('evd_' || substr(md5(random()::text || clock_timestamp()::text), 1, 26), ev, d.doc_version_id, d.title, d.court,
            jsonb_build_object('docket_entry_id', d.docket_entry_id), 'primary_confirmed', d.available_at, 'public',
            'docket|' || d.court || '|' || d.case_number || '|' || d.entry_no)
    on conflict (event_id, doc_version_id, claim) do nothing;
    select evidence_id into eid from event_evidence where event_id = ev and doc_version_id = d.doc_version_id and claim = d.title;
  end if;
  mid := 'ms_' || substr(md5(random()::text || clock_timestamp()::text), 1, 26);
  insert into event_milestones (milestone_id, event_id, milestone_type, decision_body, actual_at, status, evidence_ids)
  values (mid, ev, c.milestone_type, d.court, d.filed_at, 'occurred', case when eid is null then '{}' else array[eid] end);
  update milestone_candidates set status = 'accepted', event_id = ev, milestone_id = mid, reviewed_by = app_user_id(),
         reviewed_at = now(), review_note = p_note where candidate_id = p_candidate_id;
  return mid;
end $$;
revoke all on function review_milestone_candidate(text, text, text, text) from public;
grant execute on function review_milestone_candidate(text, text, text, text) to authenticated;
