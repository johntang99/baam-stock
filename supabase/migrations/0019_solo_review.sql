-- 0019 · contract-1.3: solo review for the shadow phase (user-approved 2026-12-01; OQ-82).
-- Append only: new tables; the approval functions gain a solo branch; the two trading CHECK constraints
-- (researcher <> reviewer, requested_by <> approved_by) become a trigger with the same rule plus the solo exception.
--
-- Solo review = the same person submits and later approves, honestly recorded as solo, never shown as two people.
-- * Research approvals (model go-live, signal definitions): allowed only when the evaluation's gate config says
--   `allow_solo_review: true`, and only 24 hours or more after the submission. Each one writes `solo_reviews`.
-- * Trading sign-offs (risk limits, mode changes): allowed only on PAPER accounts, never with real orders, and only
--   through a `trading.solo_signoff_requests` row by the same person 24 hours or more earlier with the same content.
-- * Real money still needs two different people: the trading CHECK rule stays for real accounts, and the trader
--   refuses on real accounts any signal whose definition or input model was approved solo.
-- The 24 hours are a floor in the database; configuration cannot lower them.

-- ---------------------------------------------------------------- research side
create type solo_object_type as enum ('model_version', 'signal_definition');
create table solo_reviews (
  solo_review_id text primary key check (solo_review_id ~ '^srv_'),
  object_type solo_object_type not null,
  object_id text not null,
  actor text not null,
  submitted_at timestamptz not null,
  approved_at timestamptz not null default now(),
  note text not null check (btrim(note) <> ''),
  check (approved_at >= submitted_at + interval '24 hours'),
  unique (object_type, object_id, approved_at)
);
create index solo_reviews_object_idx on solo_reviews (object_type, object_id);
create trigger solo_reviews_guard before update or delete on solo_reviews
  for each row execute function append_only_guard();

create function _solo_review(p_type text, p_id text, p_submitted timestamptz, p_allowed boolean, p_note text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not coalesce(p_allowed, false) then
    raise exception 'the submitter cannot approve their own %: this gate does not allow solo review', replace(p_type, '_', ' ')
      using errcode = '42501';
  end if;
  if now() < p_submitted + interval '24 hours' then
    raise exception 'the submitter cannot approve their own % yet: solo review only after %', replace(p_type, '_', ' '),
      to_char((p_submitted + interval '24 hours') at time zone 'America/New_York', 'YYYY-MM-DD HH24:MI "ET"')
      using errcode = '42501';
  end if;
  insert into solo_reviews (solo_review_id, object_type, object_id, actor, submitted_at, note)
  values ('srv_' || replace(gen_random_uuid()::text, '-', ''), p_type::solo_object_type, p_id, app_user_id(), p_submitted, p_note);
end $$;
revoke all on function _solo_review(text, text, timestamptz, boolean, text) from public;

-- model_approve (as in 0015) with the solo branch
create or replace function model_approve(p_model_version_id text, p_note text, p_audience text default 'internal',
                                         p_slices jsonb default null)
returns text
language plpgsql security definer set search_path = public as $$
declare
  m model_versions%rowtype;
  sub model_review_events%rowtype;
  e model_evaluations%rowtype;
  prev model_deployments%rowtype;
  dep text := 'dep_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'an approval note is required' using errcode = '22023'; end if;
  select * into m from model_versions where model_version_id = p_model_version_id for update;
  if m.model_version_id is null or m.status <> 'pending_approval' then
    raise exception 'model is not waiting for approval' using errcode = '22023';
  end if;
  select * into sub from model_review_events where model_version_id = p_model_version_id and action = 'submit'
   order by at desc limit 1;
  select * into e from model_evaluations where evaluation_id = sub.evaluation_id;
  if coalesce((e.metrics -> 'gate' ->> 'require_distinct_reviewer')::boolean, true) and sub.actor = app_user_id() then
    perform _solo_review('model_version', p_model_version_id, sub.at,
                         (e.metrics -> 'gate' ->> 'allow_solo_review')::boolean, p_note);
  end if;
  perform _audience_check(p_model_version_id, m.target_id::text, coalesce(p_audience, 'internal'), p_slices);
  select * into prev from model_deployments where target_id = m.target_id and state = 'active' for update;
  if prev.deployment_id is not null then
    if prev.to_model_version_id <> e.comparator_model_version_id then
      raise exception 'the live model changed since the evaluation; evaluate again' using errcode = '22023';
    end if;
    update model_deployments set state = 'superseded' where deployment_id = prev.deployment_id;
  end if;
  insert into model_deployments (deployment_id, target_id, scope, from_model_version_id, to_model_version_id, approved_by,
                                 approval_note, effective_at, audience, slices, state)
  values (dep, m.target_id, coalesce(m.scope, '{}'::jsonb), prev.to_model_version_id, p_model_version_id,
          app_user_id(), p_note, now(), coalesce(p_audience, 'internal')::audience,
          case when coalesce(p_audience, 'internal') = 'internal' or p_slices is null or jsonb_array_length(p_slices) = 0
               then null else jsonb_build_object('keys', p_slices) end, 'active');
  if prev.deployment_id is not null then
    perform _model_review(prev.to_model_version_id, 'retire', 'live', 'retired', 'superseded by ' || dep, null, dep);
  end if;
  perform _model_review(p_model_version_id, 'approve', 'pending_approval', 'live', p_note, e.evaluation_id, dep);
  if coalesce(p_audience, 'internal') <> 'internal' then
    perform _audit('deployment_audience_set', 'model_deployment', dep,
                   jsonb_build_object('audience', p_audience, 'slices', p_slices, 'model_version_id', p_model_version_id));
  end if;
  return dep;
end $$;

-- signal_definition_approve (as in 0017) with the solo branch; the gate setting comes from the submitted backtest
create or replace function signal_definition_approve(p_definition text, p_note text) returns text
language plpgsql security definer set search_path = public as $$
declare
  st signal_status;
  sub text;
  sub_at timestamptz;
  bt text;
  allowed boolean;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'an approval note is required' using errcode = '22023'; end if;
  select status into st from signal_definitions where signal_definition_id = p_definition for update;
  if st is distinct from 'pending_approval' then
    raise exception 'definition is not waiting for approval' using errcode = '22023';
  end if;
  select actor, at, detail ->> 'backtest_run_id' into sub, sub_at, bt from audit_log
   where object_id = p_definition and action = 'signal_submitted' order by at desc limit 1;
  if sub = app_user_id() then
    select (metrics -> 'gate' ->> 'allow_solo_review')::boolean into allowed from backtest_runs where backtest_run_id = bt;
    perform _solo_review('signal_definition', p_definition, sub_at, allowed, p_note);
  end if;
  update signal_definitions set status = 'approved' where signal_definition_id = p_definition;
  perform _audit('signal_approved', 'signal_definition', p_definition, jsonb_build_object('note', p_note));
  return p_definition;
end $$;

-- ---------------------------------------------------------------- trading side
create type trading.solo_signoff_kind as enum ('mode', 'limits');
create table trading.solo_signoff_requests (
  request_id text primary key check (request_id ~ '^ssr_'),
  account_id text not null references trading.broker_accounts,
  kind trading.solo_signoff_kind not null,
  payload jsonb not null,
  requested_by text not null check (requested_by !~ '^system'),
  note text not null check (btrim(note) <> ''),
  requested_at timestamptz not null default now()
);
create trigger solo_signoff_requests_guard before update or delete on trading.solo_signoff_requests
  for each row execute function trading.append_only();

-- the two-person CHECKs become one trigger: different people, or a matured solo request on a paper account
do $$
declare c record;
begin
  for c in select conname, conrelid::regclass::text t from pg_constraint
            where conrelid in ('trading.risk_limits'::regclass, 'trading.mode_changes'::regclass) and contype = 'c'
              and (pg_get_constraintdef(oid) ~ 'signed_by_researcher <> signed_by_reviewer'
                   or pg_get_constraintdef(oid) ~ 'requested_by <> approved_by') loop
    execute format('alter table %s drop constraint %I', c.t, c.conname);
  end loop;
end $$;

create function trading.signoff_guard() returns trigger language plpgsql as $$
declare
  first_person text;
  second_person text;
  kind text;
  payload jsonb;
  r trading.solo_signoff_requests%rowtype;
begin
  if tg_table_name = 'risk_limits' then
    first_person := new.signed_by_researcher; second_person := new.signed_by_reviewer;
    kind := 'limits'; payload := jsonb_build_object('limits', new.limits);
  else
    first_person := new.requested_by; second_person := new.approved_by;
    kind := 'mode'; payload := jsonb_build_object('mode', new.mode::text, 'real_orders', new.real_orders);
  end if;
  if first_person <> second_person then
    return new;
  end if;
  if (select a.kind from trading.broker_accounts a where a.account_id = new.account_id) <> 'paper' then
    raise exception 'a real account needs two different people (solo review is for paper accounts only)' using errcode = '23514';
  end if;
  if kind = 'mode' then  -- (plpgsql resolves new.real_orders only on mode_changes rows)
    if new.real_orders then
      raise exception 'real orders need two different people' using errcode = '23514';
    end if;
  end if;
  select * into r from trading.solo_signoff_requests where request_id = substring(new.signoff_ref from '^solo:(ssr_[A-Za-z0-9]+)$');
  if r.request_id is null or r.account_id <> new.account_id or r.requested_by <> first_person
     or r.kind::text <> kind or r.payload <> payload then
    raise exception 'one person signing both sides needs a matching solo request (signoff_ref solo:ssr_…)' using errcode = '23514';
  end if;
  if now() < r.requested_at + interval '24 hours' then
    raise exception 'solo review: confirm only after %',
      to_char((r.requested_at + interval '24 hours') at time zone 'America/New_York', 'YYYY-MM-DD HH24:MI "ET"')
      using errcode = '23514';
  end if;
  if exists (select 1 from trading.risk_limits where signoff_ref = new.signoff_ref)
     or exists (select 1 from trading.mode_changes where signoff_ref = new.signoff_ref) then
    raise exception 'solo request % was already used', r.request_id using errcode = '23514';
  end if;
  return new;
end $$;
create trigger risk_limits_signoff before insert on trading.risk_limits
  for each row execute function trading.signoff_guard();
create trigger mode_changes_signoff before insert on trading.mode_changes
  for each row execute function trading.signoff_guard();

-- ---------------------------------------------------------------- access
grant select, insert on trading.solo_signoff_requests to trader_service;
alter table solo_reviews enable row level security;
grant select on solo_reviews to authenticated;
create policy solo_reviews_read_researcher on solo_reviews for select to authenticated using (app_has_role('researcher'));
grant select on solo_reviews to trader_service;
create policy solo_reviews_read_trader on solo_reviews for select to trader_service using (true);
