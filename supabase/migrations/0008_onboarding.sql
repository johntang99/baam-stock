-- 0008 · New-company onboarding, stages 1-5 (DP 2.09-2.10; DC §3.10, §6; D-35; AC-32; contract-0.7.5; OQ-64).
-- Append-only: llm_calls.purpose gains `draft_profile`; new immutable table onboarding_audit. The onboarding page
-- writes only through the security-definer functions below (role checks inside); the stage work itself is done by
-- the Python worker (`onboarding_step` jobs, sr.onboarding.workflow).

alter type llm_purpose add value if not exists 'draft_profile';

create type onboarding_audit_action as enum ('created', 'stage_advanced', 'blocked', 'unblocked', 'item_status',
  'item_waived', 'profile_drafted', 'profile_approved', 'rejected');

create table onboarding_audit (
  audit_id text primary key check (audit_id ~ '^oaud_'),
  onboarding_id text not null references onboarding_requests,
  action onboarding_audit_action not null,
  actor text not null,
  at timestamptz not null,
  from_stage onboarding_stage,
  to_stage onboarding_stage,
  item text,
  reason text,
  detail jsonb not null default '{}'::jsonb,
  check (action <> 'item_waived' or (item is not null and coalesce(length(trim(reason)), 0) > 0))
);
create index onboarding_audit_by_request on onboarding_audit (onboarding_id, at);
create trigger onboarding_audit_append_only before update or delete on onboarding_audit
  for each row execute function forbid_mutation();
alter table onboarding_audit enable row level security;
grant select on onboarding_audit to authenticated;
create policy onboarding_audit_read_researcher on onboarding_audit for select to authenticated
  using (app_has_role('researcher'));

-- ---------------------------------------------------------------- helpers
create or replace function onb_new_id(prefix text) returns text language sql volatile as $$
  select prefix || '_' || upper(replace(gen_random_uuid()::text, '-', ''))
$$;

-- checklist item: DC {item, status, evidence (short text)}; 0.7.5 adds optional label, stage, detail (structured basis)
create or replace function onb_set_item(cl jsonb, p_item text, p_status text, p_evidence text default null,
    p_detail jsonb default null)
returns jsonb language sql immutable as $$
  select coalesce(jsonb_agg(case when e ->> 'item' = p_item
           then e || jsonb_build_object('status', p_status)
                  || case when p_evidence is null then '{}'::jsonb else jsonb_build_object('evidence', p_evidence) end
                  || case when p_detail is null then '{}'::jsonb else jsonb_build_object('detail', p_detail) end
           else e end order by ord), '[]'::jsonb)
    from jsonb_array_elements(cl) with ordinality as t(e, ord)
$$;

create or replace function onb_audit(p_id text, p_action text, p_actor text, p_from onboarding_stage,
    p_to onboarding_stage, p_item text, p_reason text, p_detail jsonb) returns void
language sql security definer set search_path = public as $$
  insert into onboarding_audit (audit_id, onboarding_id, action, actor, at, from_stage, to_stage, item, reason, detail)
  values (onb_new_id('oaud'), p_id, p_action::onboarding_audit_action, p_actor, now(), p_from, p_to, p_item, p_reason,
          coalesce(p_detail, '{}'::jsonb))
$$;
revoke all on function onb_audit(text, text, text, onboarding_stage, onboarding_stage, text, text, jsonb) from public;

create or replace function onb_get(p_id text) returns onboarding_requests
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests;
begin
  select * into r from onboarding_requests where onboarding_id = p_id for update;
  if not found then raise exception 'unknown onboarding %', p_id using errcode = '22023'; end if;
  return r;
end $$;
revoke all on function onb_get(text) from public;

-- ---------------------------------------------------------------- page functions (DC §6 /api/ops/onboarding)
create or replace function create_onboarding(p_ticker text, p_target_tier text) returns table (onboarding_id text, created boolean)
language plpgsql security definer set search_path = public as $$
declare t text := upper(trim(p_ticker)); rid text;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  if t !~ '^[A-Z][A-Z.\-]{0,9}$' then raise exception 'ticker must look like NVDA or BRK.B' using errcode = '22023'; end if;
  if p_target_tier not in ('pilot', 'batch2', 'peer_only', 'reference') then
    raise exception 'target_tier: pilot | batch2 | peer_only | reference' using errcode = '22023';
  end if;
  select o.onboarding_id into rid from onboarding_requests o
   where o.ticker = t and o.stage not in ('rejected', 'active') limit 1;
  if rid is not null then return query select rid, false; return; end if;
  rid := onb_new_id('onb');
  insert into onboarding_requests (onboarding_id, ticker, requested_by, target_tier)
  values (rid, t, app_user_id(), p_target_tier::onboarding_tier);
  perform onb_audit(rid, 'created', app_user_id(), null, 'draft', null, null, jsonb_build_object('target_tier', p_target_tier));
  insert into jobs (job_id, job_type, onboarding_id, payload, idempotency_key, run_after)
  values (onb_new_id('job'), 'onboarding_step', rid, jsonb_build_object('onboarding_id', rid, 'actor', app_user_id()),
          'onb|' || rid || '|draft|create', now());
  return query select rid, true;
end $$;

create or replace function request_onboarding_advance(p_id text) returns text
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests; j text; k text;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  r := onb_get(p_id);
  if r.stage in ('blocked', 'rejected', 'active', 'paused') then
    raise exception 'cannot advance from %', r.stage using errcode = '22023';
  end if;
  k := 'onb|' || p_id || '|' || r.stage || '|' || to_char(date_trunc('minute', now() at time zone 'UTC'), 'YYYY-MM-DD"T"HH24:MI');
  insert into jobs (job_id, job_type, onboarding_id, payload, idempotency_key, run_after)
  values (onb_new_id('job'), 'onboarding_step', p_id, jsonb_build_object('onboarding_id', p_id, 'actor', app_user_id()), k, now())
  on conflict (idempotency_key) do nothing;
  select x.job_id into j from jobs x where x.idempotency_key = k;
  return j;
end $$;

create or replace function block_onboarding(p_id text, p_reason text) returns void
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(length(trim(p_reason)), 0) = 0 then raise exception 'reason required' using errcode = '22023'; end if;
  r := onb_get(p_id);
  if r.stage in ('blocked', 'rejected') then return; end if;
  update onboarding_requests set stage = 'blocked', blocked_reason = p_reason where onboarding_id = p_id;
  perform onb_audit(p_id, 'blocked', app_user_id(), r.stage, 'blocked', null, p_reason, '{}');
  insert into alerts (alert_id, severity, kind, ref, opened_at, message)
  values (onb_new_id('alert'), 'warning', 'onboarding_blocked', p_id, now(), r.ticker || ' 接入受阻：' || p_reason);
end $$;

-- Back to the stage it was blocked from; refused while a checklist item is still `failed` (fix it or waive it).
create or replace function unblock_onboarding(p_id text) returns text
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests; back onboarding_stage;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  r := onb_get(p_id);
  if r.stage <> 'blocked' then return r.stage::text; end if;
  if exists (select 1 from jsonb_array_elements(r.checklist) e where e ->> 'status' = 'failed') then
    raise exception 'checklist items still failed: fix or waive them first' using errcode = '22023';
  end if;
  select a.from_stage into back from onboarding_audit a
   where a.onboarding_id = p_id and a.action = 'blocked' order by a.at desc limit 1;
  back := coalesce(back, 'draft');
  update onboarding_requests set stage = back, blocked_reason = null where onboarding_id = p_id;
  perform onb_audit(p_id, 'unblocked', app_user_id(), 'blocked', back, null, null, '{}');
  update alerts set resolved_at = now() where ref = p_id and kind = 'onboarding_blocked' and resolved_at is null;
  return back::text;
end $$;

-- AC-32: an admin waiver is written to the audit table with its reason
create or replace function waive_onboarding_item(p_id text, p_item text, p_reason text) returns void
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests; prev text;
begin
  if not app_has_role('admin') then raise exception 'only admin may waive' using errcode = '42501'; end if;
  if coalesce(length(trim(p_reason)), 0) = 0 then raise exception 'reason required' using errcode = '22023'; end if;
  r := onb_get(p_id);
  select e ->> 'status' into prev from jsonb_array_elements(r.checklist) e where e ->> 'item' = p_item;
  if prev is null then raise exception 'unknown checklist item %', p_item using errcode = '22023'; end if;
  if prev in ('done', 'waived') then return; end if;
  update onboarding_requests set checklist = onb_set_item(checklist, p_item, 'waived') where onboarding_id = p_id;
  perform onb_audit(p_id, 'item_waived', app_user_id(), r.stage, r.stage, p_item, p_reason,
                    jsonb_build_object('previous_status', prev));
end $$;

-- Stage 2: the reviewer's (edited) profile becomes a new company_profile_versions row
create or replace function approve_onboarding_profile(p_id text, p_profile jsonb, p_target_tier text default null) returns text
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests; co text; v int; pid text; tpl text;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  r := onb_get(p_id);
  if r.stage <> 'profile_review' then raise exception 'not in profile_review' using errcode = '22023'; end if;
  select s.company_id into co from securities s join security_identifiers i using (security_id)
   where i.id_type = 'ticker' and i.value = r.ticker and i.valid_to is null limit 1;
  if co is null then raise exception 'identifiers not resolved yet' using errcode = '22023'; end if;
  tpl := coalesce(p_profile ->> 'industry_template', 'generic');
  if not exists (select 1 from industry_templates where template_id::text = tpl) then
    raise exception 'unknown industry_template %', tpl using errcode = '22023';
  end if;
  select coalesce(max(version), 0) + 1 into v from company_profile_versions where company_id = co;
  pid := 'cpv_' || lower(replace(r.ticker, '.', '_')) || '_v' || v;
  insert into company_profile_versions (profile_version_id, company_id, version, effective_from, key_metrics, exposures,
         official_sources, priority_rules_version, industry_template, valuation_peers)
  values (pid, co, v, now(),
          coalesce(array(select jsonb_array_elements_text(p_profile -> 'key_metrics')), '{}'),
          coalesce(p_profile -> 'exposures', '{}'::jsonb) || jsonb_build_object('review_status', 'reviewed',
              'reviewed_by', app_user_id(), 'onboarding_id', p_id),
          coalesce(p_profile -> 'official_sources', '{}'::jsonb), 'prio-0.1', tpl::industry_template, '{}');
  update onboarding_requests
     set profile_version_id = pid, approved_by = app_user_id(),
         target_tier = coalesce(p_target_tier, target_tier::text)::onboarding_tier,
         checklist = onb_set_item(checklist, 'profile', 'done', 'profile_version_id=' || pid,
                                  jsonb_build_object('profile_version_id', pid))
   where onboarding_id = p_id;
  perform onb_audit(p_id, 'profile_approved', app_user_id(), r.stage, r.stage, 'profile', null,
                    jsonb_build_object('profile_version_id', pid, 'target_tier', coalesce(p_target_tier, r.target_tier::text)));
  return pid;
end $$;

create or replace function reject_onboarding(p_id text, p_reason text) returns void
language plpgsql security definer set search_path = public as $$
declare r onboarding_requests;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(length(trim(p_reason)), 0) = 0 then raise exception 'reason required' using errcode = '22023'; end if;
  r := onb_get(p_id);
  update onboarding_requests set stage = 'rejected' where onboarding_id = p_id;
  perform onb_audit(p_id, 'rejected', app_user_id(), r.stage, 'rejected', null, p_reason, '{}');
end $$;

revoke all on function create_onboarding(text, text), request_onboarding_advance(text), block_onboarding(text, text),
  unblock_onboarding(text), waive_onboarding_item(text, text, text), approve_onboarding_profile(text, jsonb, text),
  reject_onboarding(text, text) from public;
grant execute on function create_onboarding(text, text), request_onboarding_advance(text), block_onboarding(text, text),
  unblock_onboarding(text), waive_onboarding_item(text, text, text), approve_onboarding_profile(text, jsonb, text),
  reject_onboarding(text, text) to authenticated;

do $$
begin
  if exists (select from pg_publication where pubname = 'supabase_realtime') then
    alter publication supabase_realtime add table onboarding_requests;
  end if;
end $$;
