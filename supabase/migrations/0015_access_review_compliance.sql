-- 0015 · Staged access, error review, drift and recalibration, forecast-vs-actual back office, compliance and audit
-- (DP 3.10-3.13, 3.15; MP §7.1, §12; D-33, D-37, D-44; MEMO E-6; contract-0.7.9; AC-31, AC-55; OQ-74).
-- * Visibility levels (D-33): every viewer account has a level (access_grants, invitation only); a published forecast
--   is shown to a viewer only when (a) the viewer's level reaches the target's level (regular_60m_move -> v1,
--   regular_60m -> v2, other targets -> v3), (b) the model that made it was deployed at that level or higher and
--   (c) for v2 and up, the forecast's slice (security x time of day x news) is one of the deployment's passing
--   slices (model_deployments.slices = {"keys": [...]}). Researchers and above see everything, as before. Levels are only opened by a reviewer, and only up to
--   what the latest audience assessment of the model passed (config/gates/audience-0.1.yaml).
-- * error_review_items / error_reviews: the large-error review queue and its cause tags (MEMO E-6, MP §7.1 ⑤).
-- * drift_checks: recent 20 sessions vs the reference, session-block bootstrap (MP §7.1 ④); fva_reports: grouped
--   accuracy, calibration by slot and residuals for the back-office page (MP §7.1 ②③).
-- * compliance_runs: restricted content and display-licence checks (MP runbook 疑似泄露材料); audit_log: one
--   append-only row per access, audience, review and compliance action (the other lifecycles keep their own logs).
-- Nothing here changes a published forecast or a settlement.

alter type alert_kind add value if not exists 'compliance';
alter type job_type add value if not exists 'fva_daily';
alter type job_type add value if not exists 'compliance_check';

create type app_role_name as enum ('none', 'viewer', 'researcher', 'reviewer', 'admin');
create type access_action as enum ('grant', 'change', 'revoke');
create type review_queue_reason as enum ('outside_p80', 'confident_miss');
create type error_cause as enum ('news_missed', 'time_misaligned', 'benchmark_issue', 'data_delay', 'wrong_attribution',
                                 'regime_shift', 'true_surprise', 'other');
create type error_follow_up as enum ('none', 'data_fix', 'extraction_fix', 'event_taxonomy', 'llm_eval_sample',
                                     'feature_candidate', 'calibration_review');
create type drift_result as enum ('ok', 'drift', 'insufficient');
create type compliance_status as enum ('pass', 'findings');

alter table predictions add column audience_slice text;

-- ---------------------------------------------------------------- access (invitation only)
create table access_invitations (
  invitation_id text primary key check (invitation_id ~ '^inv_'),
  email text not null check (email = lower(btrim(email)) and email like '%_@_%'),
  app_role app_role_name not null check (app_role <> 'none'),
  audience audience not null,
  invited_by text not null,
  note text,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  accepted_user_id text,
  revoked_at timestamptz,
  revoked_by text,
  revoke_reason text,
  check (app_role <> 'viewer' or audience <> 'internal'),
  check (app_role = 'viewer' or audience = 'internal'),
  check ((accepted_at is null) = (accepted_user_id is null)),
  check ((revoked_at is null) = (revoked_by is null) and (revoked_at is null) = (revoke_reason is null)),
  check (accepted_at is null or revoked_at is null)
);
create unique index access_invitations_open on access_invitations (email) where accepted_at is null and revoked_at is null;

create table access_grants (
  grant_id text primary key check (grant_id ~ '^agr_'),
  seq bigint not null generated always as identity,
  user_id text not null,
  action access_action not null,
  app_role app_role_name not null,
  audience audience not null,
  invitation_id text references access_invitations,
  actor text not null,
  reason text,
  at timestamptz not null default now(),
  check ((action = 'revoke') = (app_role = 'none')),
  check (app_role <> 'viewer' or audience <> 'internal'),
  check (app_role in ('viewer', 'none') or audience = 'internal'),
  check (action = 'grant' or reason is not null)
);
create index access_grants_user_idx on access_grants (user_id, seq desc);

-- ---------------------------------------------------------------- audience assessments (D-33 levels per model)
create table audience_assessments (
  assessment_id text primary key check (assessment_id ~ '^aas_'),
  model_version_id text not null references model_versions,
  target_id target_id not null,
  config_version text not null,
  eligible_audience audience not null,
  passing_slices jsonb not null default '[]'::jsonb check (jsonb_typeof(passing_slices) = 'array'),
  slice_results jsonb not null,
  failed_conditions text[] not null default '{}',
  metrics jsonb not null,
  as_of timestamptz not null,
  created_at timestamptz not null default now()
);
create index audience_assessments_model_idx on audience_assessments (model_version_id, created_at desc);

-- ---------------------------------------------------------------- error review queue (E-6)
create table error_review_items (
  item_id text primary key check (item_id ~ '^erq_'),
  prediction_id text not null unique references predictions,
  security_id text not null references securities,
  target_id target_id not null,
  session_date date not null,
  schedule_slot_id text,
  reason review_queue_reason not null,
  severity numeric not null check (severity >= 0),
  detail jsonb not null,
  queue_version text not null,
  added_at timestamptz not null
);
create index error_review_items_added_idx on error_review_items (added_at desc);

create table error_reviews (
  review_id text primary key check (review_id ~ '^erv_'),
  item_id text not null references error_review_items,
  cause error_cause not null,
  follow_up error_follow_up not null default 'none',
  note text,
  reviewer text not null,
  at timestamptz not null default now(),
  check (cause <> 'other' or coalesce(btrim(note), '') <> '')
);
create index error_reviews_item_idx on error_reviews (item_id, at desc);

-- ---------------------------------------------------------------- drift checks and forecast-vs-actual reports
create table drift_checks (
  drift_check_id text primary key check (drift_check_id ~ '^dft_'),
  target_id target_id not null,
  model_version_id text not null references model_versions,
  as_of timestamptz not null,
  config_version text not null,
  metric text not null,
  recent jsonb not null,
  reference jsonb not null,
  diff numeric,
  ci95 jsonb,
  result drift_result not null,
  by_group jsonb not null default '[]'::jsonb,
  alert_id text references alerts,
  recalibration_model_version_id text references model_versions,
  created_at timestamptz not null default now(),
  check (result <> 'drift' or (diff is not null and ci95 is not null))
);
create index drift_checks_target_idx on drift_checks (target_id, as_of desc);

create table fva_reports (
  report_id text primary key check (report_id ~ '^fvr_'),
  target_id target_id not null,
  as_of timestamptz not null,
  config_version text not null,
  window_sessions int not null check (window_sessions > 0),
  model_version_ids text[] not null,
  groups jsonb not null,
  calibration_by_slot jsonb not null,
  flags jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);
create index fva_reports_target_idx on fva_reports (target_id, as_of desc);

-- ---------------------------------------------------------------- compliance and audit
create table compliance_runs (
  compliance_run_id text primary key check (compliance_run_id ~ '^cpl_'),
  as_of timestamptz not null,
  config_version text not null,
  status compliance_status not null,
  checks jsonb not null,
  findings jsonb not null,
  alert_id text references alerts,
  created_at timestamptz not null default now(),
  check ((status = 'pass') = (jsonb_array_length(findings) = 0))
);

create table audit_log (
  audit_id text primary key check (audit_id ~ '^alog_'),
  actor text not null,
  action text not null check (action ~ '^[a-z_]+$'),
  object_type text not null,
  object_id text not null,
  at timestamptz not null default now(),
  detail jsonb not null default '{}'::jsonb
);
create index audit_log_object_idx on audit_log (object_type, object_id, at);
create index audit_log_at_idx on audit_log (at desc);

do $$
declare t text;
begin
  foreach t in array array['access_grants', 'audience_assessments', 'error_review_items', 'error_reviews', 'drift_checks',
                           'fva_reports', 'compliance_runs', 'audit_log'] loop
    execute format('create trigger %I before update or delete on %I for each row execute function append_only_guard()',
                   t || '_guard', t);
  end loop;
end $$;

-- an invitation is accepted or revoked once; nothing else about it changes
create function access_invitations_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'IMMUTABLE: invitation % cannot be deleted', old.invitation_id using errcode = 'P0001';
  end if;
  if (to_jsonb(new) - array['accepted_at', 'accepted_user_id', 'revoked_at', 'revoked_by', 'revoke_reason'])
       is distinct from (to_jsonb(old) - array['accepted_at', 'accepted_user_id', 'revoked_at', 'revoked_by', 'revoke_reason'])
     or old.accepted_at is not null or old.revoked_at is not null then
    raise exception 'IMMUTABLE: invitation % can only be accepted or revoked once', old.invitation_id using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger access_invitations_guard before update or delete on access_invitations
  for each row execute function access_invitations_guard();

-- ---------------------------------------------------------------- helpers
create or replace function _audit(p_action text, p_object_type text, p_object_id text, p_detail jsonb default '{}'::jsonb)
returns text language plpgsql security definer set search_path = public as $$
declare id text := 'alog_' || replace(gen_random_uuid()::text, '-', '');
begin
  insert into audit_log (audit_id, actor, action, object_type, object_id, detail)
  values (id, coalesce(app_user_id(), 'system'), p_action, p_object_type, p_object_id, coalesce(p_detail, '{}'::jsonb));
  return id;
end $$;
revoke all on function _audit(text, text, text, jsonb) from public;

-- the latest grant decides; a revoke wins over the JWT at once (the JWT keeps its role until it expires)
create or replace function access_current(p_user_id text) returns table (app_role text, audience text)
language sql stable security definer set search_path = public as $$
  select g.app_role::text, g.audience::text from access_grants g where g.user_id = p_user_id order by g.seq desc limit 1
$$;
revoke all on function access_current(text) from public;
grant execute on function access_current(text) to anon, authenticated;

create or replace function app_role() returns text language sql stable as $$
  select coalesce((select a.app_role from access_current(app_user_id()) a),
                  app_jwt() -> 'app_metadata' ->> 'app_role', 'none')
$$;

create or replace function audience_rank(a text) returns int language sql immutable as $$
  select case a when 'selected_v1' then 1 when 'selected_v2' then 2 when 'selected_v3' then 3 when 'internal' then 4
                else 0 end
$$;
-- = config/gates/audience-0.1.yaml target_levels (tests compare the two)
create or replace function audience_required(p_target_id text) returns text language sql immutable as $$
  select case p_target_id when 'regular_60m_move' then 'selected_v1' when 'regular_60m' then 'selected_v2'
                          else 'selected_v3' end
$$;
-- researchers and above: internal (everything); a viewer: the level of their grant (a JWT claim only for accounts
-- created before invitations existed); otherwise none
create or replace function app_audience() returns text language sql stable as $$
  select case when app_has_role('researcher') then 'internal'
              when not app_has_role('viewer') then 'none'
              else coalesce((select a.audience from access_current(app_user_id()) a),
                            app_jwt() -> 'app_metadata' ->> 'app_audience', 'none') end
$$;
grant execute on function audience_rank(text), audience_required(text), app_audience() to anon, authenticated;

-- is this published forecast open to the signed-in viewer's level (D-33)? The deployment in force when it was
-- published decides (the newest one of its target effective by then): closing a level hides what is published
-- after it; a superseded model's earlier forecasts keep the level they were published under.
create or replace function prediction_audience_ok(p_target_row_id text, p_run_id text, p_slice text,
                                                  p_published_at timestamptz) returns boolean
language sql stable security definer set search_path = public as $$
  select coalesce((
    select d.to_model_version_id = r.model_version_id
       and d.audience <> 'internal'  -- internal = not opened to any level
       and audience_rank(app_audience()) >= audience_rank(audience_required(t.target_id::text))
       and audience_rank(d.audience::text) >= audience_rank(audience_required(t.target_id::text))
       and (audience_rank(audience_required(t.target_id::text)) < 2
            or (p_slice is not null and coalesce(d.slices -> 'keys', '[]'::jsonb) ? p_slice))
      from prediction_targets t
      join prediction_runs r on r.run_id = p_run_id
      join lateral (select * from model_deployments x where x.target_id = t.target_id and x.effective_at <= p_published_at
                     order by x.effective_at desc, x.deployment_id desc limit 1) d on true
     where t.target_row_id = p_target_row_id), false)
$$;
-- accuracy rollups: viewers only for unsliced targets (v1) whose live model is open at their level; sliced targets'
-- rollups mix passing and failing slices, so they stay with researchers (OQ-74)
create or replace function rollup_audience_ok(p_target_id text) returns boolean
language sql stable security definer set search_path = public as $$
  select audience_rank(audience_required(p_target_id)) < 2
     and audience_rank(app_audience()) >= audience_rank(audience_required(p_target_id))
     and exists (select 1 from model_deployments d where d.target_id::text = p_target_id and d.state = 'active'
                    and d.audience <> 'internal'
                    and audience_rank(d.audience::text) >= audience_rank(audience_required(p_target_id)))
$$;
revoke all on function prediction_audience_ok(text, text, text, timestamptz), rollup_audience_ok(text) from public;
grant execute on function prediction_audience_ok(text, text, text, timestamptz), rollup_audience_ok(text) to authenticated;

drop policy predictions_read on predictions;
create policy predictions_read on predictions for select to authenticated using (
  (app_has_role('researcher')
   or (app_has_role('viewer')
       and (display_tier = 'scenario_only'
            or (display_tier = 'validated_public'
                and prediction_audience_ok(target_row_id, run_id, audience_slice, published_at)))))
  and (sampling_rule <> 'user_supplement'
       or supplement_visible((select r.trigger_ref from prediction_runs r where r.run_id = predictions.run_id))));

drop policy forecast_accuracy_rollups_read_viewer on forecast_accuracy_rollups;
create policy forecast_accuracy_rollups_read on forecast_accuracy_rollups for select to authenticated using (
  app_has_role('researcher') or (app_has_role('viewer') and rollup_audience_ok(target_id::text)));

-- ---------------------------------------------------------------- read policies for the new tables
grant select on access_invitations, access_grants, audience_assessments, error_review_items, error_reviews, drift_checks,
  fva_reports, compliance_runs, audit_log to authenticated;
alter table access_invitations enable row level security;
alter table access_grants enable row level security;
create policy access_invitations_read on access_invitations for select to authenticated using (app_has_role('admin'));
create policy access_grants_read on access_grants for select to authenticated using (
  app_has_role('admin') or user_id = app_user_id());
do $$
declare t text;
begin
  foreach t in array array['audience_assessments', 'error_review_items', 'error_reviews', 'drift_checks', 'fva_reports',
                           'compliance_runs', 'audit_log'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (app_has_role(''researcher''))',
                   t || '_read_researcher', t);
  end loop;
end $$;

-- ---------------------------------------------------------------- access functions (admin; acceptance: service role)
create or replace function access_invite(p_email text, p_role text, p_audience text, p_note text default null,
                                         p_valid_days int default 14) returns text
language plpgsql security definer set search_path = public as $$
declare id text := 'inv_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('admin') then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_valid_days is null or p_valid_days < 1 or p_valid_days > 60 then
    raise exception 'an invitation is valid for 1 to 60 days' using errcode = '22023';
  end if;
  insert into access_invitations (invitation_id, email, app_role, audience, invited_by, note, expires_at)
  values (id, lower(btrim(p_email)), p_role::app_role_name, p_audience::audience, app_user_id(), p_note,
          now() + make_interval(days => p_valid_days));
  perform _audit('access_invited', 'access_invitation', id,
                 jsonb_build_object('app_role', p_role, 'audience', p_audience, 'valid_days', p_valid_days));
  return id;
exception when unique_violation then
  raise exception 'an open invitation for this address already exists' using errcode = '23505';
end $$;

create or replace function access_invitation_revoke(p_invitation_id text, p_reason text) returns text
language plpgsql security definer set search_path = public as $$
begin
  if not app_has_role('admin') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_reason), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  update access_invitations set revoked_at = now(), revoked_by = app_user_id(), revoke_reason = p_reason
   where invitation_id = p_invitation_id and accepted_at is null and revoked_at is null;
  if not found then raise exception 'invitation is not open' using errcode = '22023'; end if;
  perform _audit('invitation_revoked', 'access_invitation', p_invitation_id, jsonb_build_object('reason', p_reason));
  return p_invitation_id;
end $$;

-- called by the web server with the service role when an invited person signs in for the first time; the server
-- then writes the same role into the account's app_metadata (OQ-74)
create or replace function access_accept(p_invitation_id text, p_user_id text, p_email text)
returns table (grant_id text, app_role text, audience text)
language plpgsql security definer set search_path = public as $$
declare
  i access_invitations%rowtype;
  gid text := 'agr_' || replace(gen_random_uuid()::text, '-', '');
begin
  select * into i from access_invitations where invitation_id = p_invitation_id for update;
  if i.invitation_id is null or i.accepted_at is not null or i.revoked_at is not null then
    raise exception 'invitation is not open' using errcode = '22023';
  end if;
  if i.expires_at < now() then raise exception 'invitation expired' using errcode = '22023'; end if;
  if i.email <> lower(btrim(p_email)) then
    raise exception 'invitation was sent to another address' using errcode = '42501';
  end if;
  update access_invitations set accepted_at = now(), accepted_user_id = p_user_id where invitation_id = p_invitation_id;
  insert into access_grants (grant_id, user_id, action, app_role, audience, invitation_id, actor)
  values (gid, p_user_id, 'grant', i.app_role, i.audience, i.invitation_id, p_user_id);
  insert into audit_log (audit_id, actor, action, object_type, object_id, detail)
  values ('alog_' || replace(gen_random_uuid()::text, '-', ''), p_user_id, 'access_accepted', 'access_grant', gid,
          jsonb_build_object('invitation_id', i.invitation_id, 'app_role', i.app_role, 'audience', i.audience));
  return query select gid, i.app_role::text, i.audience::text;
end $$;

create or replace function access_change(p_user_id text, p_role text, p_audience text, p_reason text) returns text
language plpgsql security definer set search_path = public as $$
declare gid text := 'agr_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('admin') then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_user_id = app_user_id() then raise exception 'an admin cannot change their own access' using errcode = '42501'; end if;
  if coalesce(btrim(p_reason), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  if p_role = 'none' then raise exception 'use access_revoke' using errcode = '22023'; end if;
  insert into access_grants (grant_id, user_id, action, app_role, audience, actor, reason)
  values (gid, p_user_id, 'change', p_role::app_role_name, p_audience::audience, app_user_id(), p_reason);
  perform _audit('access_changed', 'access_grant', gid,
                 jsonb_build_object('user_id', p_user_id, 'app_role', p_role, 'audience', p_audience, 'reason', p_reason));
  return gid;
end $$;

create or replace function access_revoke(p_user_id text, p_reason text) returns text
language plpgsql security definer set search_path = public as $$
declare gid text := 'agr_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('admin') then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_user_id = app_user_id() then raise exception 'an admin cannot revoke their own access' using errcode = '42501'; end if;
  if coalesce(btrim(p_reason), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  insert into access_grants (grant_id, user_id, action, app_role, audience, actor, reason)
  values (gid, p_user_id, 'revoke', 'none', 'internal', app_user_id(), p_reason);
  perform _audit('access_revoked', 'access_grant', gid, jsonb_build_object('user_id', p_user_id, 'reason', p_reason));
  return gid;
end $$;

-- ---------------------------------------------------------------- approval with a visibility level (D-33)
create or replace function _audience_check(p_model_version_id text, p_target_id text, p_audience text, p_slices jsonb)
returns void language plpgsql stable security definer set search_path = public as $$
declare
  a audience_assessments%rowtype;
  need text := audience_required(p_target_id);
  s text;
begin
  if p_audience = 'internal' then
    if p_slices is not null and jsonb_array_length(p_slices) > 0 then
      raise exception 'slices only apply to a visibility level' using errcode = '22023';
    end if;
    return;
  end if;
  if audience_rank(p_audience) < audience_rank(need) then
    raise exception 'audience_below_target_level: % needs % or internal', p_target_id, need using errcode = '22023';
  end if;
  select * into a from audience_assessments where model_version_id = p_model_version_id
   order by created_at desc, assessment_id desc limit 1;
  if a.assessment_id is null then
    raise exception 'audience_not_assessed: assess % before opening it to %', p_model_version_id, p_audience
      using errcode = '22023';
  end if;
  if a.eligible_audience = 'internal' or audience_rank(a.eligible_audience::text) < audience_rank(p_audience) then
    raise exception 'audience_not_passed: % passed % (%)', p_model_version_id, a.eligible_audience,
      array_to_string(a.failed_conditions, ', ') using errcode = '22023';
  end if;
  if audience_rank(need) >= 2 then
    if p_slices is null or jsonb_typeof(p_slices) <> 'array' or jsonb_array_length(p_slices) = 0 then
      raise exception 'slices_required: % opens only passing slices', p_target_id using errcode = '22023';
    end if;
    for s in select jsonb_array_elements_text(p_slices) loop
      if not a.passing_slices ? s then
        raise exception 'slice_not_passed: %', s using errcode = '22023';
      end if;
    end loop;
  elsif p_slices is not null and jsonb_array_length(p_slices) > 0 then
    raise exception 'slices only apply to sliced targets' using errcode = '22023';
  end if;
end $$;
revoke all on function _audience_check(text, text, text, jsonb) from public;

drop function model_approve(text, text, text);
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
    raise exception 'the submitter cannot approve their own model' using errcode = '42501';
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

-- open or narrow the visibility level of the live model without a new model (分步开放): the active deployment is
-- superseded by an identical one with the new level; raising it needs a passing assessment, narrowing never does
create or replace function deployment_set_audience(p_deployment_id text, p_audience text, p_slices jsonb, p_note text)
returns text
language plpgsql security definer set search_path = public as $$
declare
  d model_deployments%rowtype;
  dep text := 'dep_' || replace(gen_random_uuid()::text, '-', '');
  narrowing boolean;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'a note is required' using errcode = '22023'; end if;
  select * into d from model_deployments where deployment_id = p_deployment_id for update;
  if d.deployment_id is null or d.state <> 'active' then
    raise exception 'only the active deployment can change its visibility level' using errcode = '22023';
  end if;
  narrowing := p_audience = 'internal'
    or (audience_rank(p_audience) <= audience_rank(d.audience::text) and d.audience <> 'internal'
        and (p_slices is null or (d.slices is not null and d.slices -> 'keys' @> p_slices)));
  if not narrowing then
    perform _audience_check(d.to_model_version_id, d.target_id::text, p_audience, p_slices);
  elsif p_audience <> 'internal' and audience_rank(audience_required(d.target_id::text)) >= 2
        and (p_slices is null or jsonb_array_length(p_slices) = 0) then
    raise exception 'slices_required: use internal to close every slice' using errcode = '22023';
  end if;
  update model_deployments set state = 'superseded' where deployment_id = p_deployment_id;
  insert into model_deployments (deployment_id, target_id, scope, from_model_version_id, to_model_version_id, approved_by,
                                 approval_note, effective_at, audience, slices, state)
  values (dep, d.target_id, d.scope, d.to_model_version_id, d.to_model_version_id, app_user_id(),
          'audience ' || d.audience || ' -> ' || p_audience || ': ' || p_note, now(), p_audience::audience,
          case when p_audience = 'internal' or p_slices is null or jsonb_array_length(p_slices) = 0 then null
               else jsonb_build_object('keys', p_slices) end, 'active');
  perform _audit('deployment_audience_changed', 'model_deployment', dep,
                 jsonb_build_object('from_deployment_id', p_deployment_id, 'from_audience', d.audience, 'audience', p_audience,
                                    'from_slices', d.slices, 'slices', p_slices, 'note', p_note));
  return dep;
end $$;

-- ---------------------------------------------------------------- error review tags (researcher+)
create or replace function error_review_tag(p_item_id text, p_cause text, p_follow_up text default 'none',
                                            p_note text default null) returns text
language plpgsql security definer set search_path = public as $$
declare id text := 'erv_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  if not exists (select 1 from error_review_items where item_id = p_item_id) then
    raise exception 'unknown review item' using errcode = '22023';
  end if;
  insert into error_reviews (review_id, item_id, cause, follow_up, note, reviewer)
  values (id, p_item_id, p_cause::error_cause, coalesce(p_follow_up, 'none')::error_follow_up, nullif(btrim(p_note), ''),
          app_user_id());
  perform _audit('error_review_tagged', 'error_review_item', p_item_id,
                 jsonb_build_object('review_id', id, 'cause', p_cause, 'follow_up', p_follow_up));
  return id;
end $$;

-- ---------------------------------------------------------------- views for the back office
create view error_review_queue with (security_invoker = true) as
select i.*, r.review_id, r.cause, r.follow_up, r.note, r.reviewer, r.at as reviewed_at,
       (select count(*) from error_reviews x where x.item_id = i.item_id) as n_reviews
  from error_review_items i
  left join lateral (select * from error_reviews x where x.item_id = i.item_id order by x.at desc, x.review_id desc limit 1) r
    on true;

create view audit_trail with (security_invoker = true) as
select 'audit_log'::text as source, audit_id as id, actor, action, object_type, object_id, at, detail from audit_log
union all
select 'onboarding_audit', audit_id, actor, action::text, 'onboarding_request', onboarding_id, at,
       jsonb_strip_nulls(jsonb_build_object('from_stage', from_stage, 'to_stage', to_stage, 'item', item,
                                            'reason', reason))
  from onboarding_audit
union all
select 'model_review_events', review_event_id, actor, action::text, 'model_version', model_version_id, at,
       jsonb_strip_nulls(jsonb_build_object('from_status', from_status, 'to_status', to_status, 'note', note,
                                            'evaluation_id', evaluation_id, 'deployment_id', deployment_id))
  from model_review_events
union all
select 'alerts', alert_id, acknowledged_by, 'alert_acknowledged', 'alert', alert_id, acknowledged_at,
       jsonb_build_object('kind', kind, 'severity', severity)
  from alerts where acknowledged_at is not null;
grant select on error_review_queue, audit_trail to authenticated;

do $$
declare f text;
begin
  foreach f in array array['access_invite(text, text, text, text, int)', 'access_invitation_revoke(text, text)',
                           'access_change(text, text, text, text)', 'access_revoke(text, text)',
                           'model_approve(text, text, text, jsonb)', 'deployment_set_audience(text, text, jsonb, text)',
                           'error_review_tag(text, text, text, text)'] loop
    execute format('revoke all on function %s from public', f);
    execute format('grant execute on function %s to authenticated', f);
  end loop;
end $$;
revoke all on function access_accept(text, text, text) from public;  -- service role only
