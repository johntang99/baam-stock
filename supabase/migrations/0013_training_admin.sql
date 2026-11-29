-- 0013 · Training back office: evaluations, shadow pairing, approvals, deployments and rollback
-- (DP 3.01-3.07; DC §3.8; D-21, D-33; MP §2.2; contract-0.7.8; OQ-72).
-- * model_evaluations / model_deployments: the DC §3.8 tables (schema-only until now).
-- * model_review_events: append-only log of every lifecycle step of a model version (who, when, why).
-- * training_dataset_diffs: row-level comparison of two dataset versions (added / removed / corrected / filtered).
-- * predictions.shadow_of_prediction_id: a shadow forecast names the live forecast made at the same point for the
--   same window (same publish time, same t0 rule); shadow forecasts are never primary and always internal_shadow.
-- * model_versions.param_summary: a compact view of the fitted parameters for the parameter comparison page.
-- * Lifecycle functions (the page's only writes): enter shadow, submit for approval, approve, reject, roll back.
--   Thresholds are never written here: submit and approve read the ones recorded on the evaluation, which come
--   from config/gates/<version>.yaml. Nothing turns a model live on its own; a reviewer approves every deployment.

create type gate_result as enum ('pass', 'fail', 'inconclusive');
create type audience as enum ('internal', 'selected_v1', 'selected_v2', 'selected_v3');
create type deployment_state as enum ('active', 'rolled_back', 'superseded');
create type review_action as enum ('enter_shadow', 'submit', 'approve', 'reject', 'rollback', 'retire');

alter table predictions add column shadow_of_prediction_id text references predictions;
alter table predictions add constraint predictions_shadow_internal
  check (shadow_of_prediction_id is null or (not is_primary and display_tier = 'internal_shadow'));
create index predictions_shadow_idx on predictions (shadow_of_prediction_id) where shadow_of_prediction_id is not null;
alter table model_versions add column param_summary jsonb;

create table model_evaluations (
  evaluation_id text primary key check (evaluation_id ~ '^eval_'),
  candidate_model_version_id text not null references model_versions,
  comparator_model_version_id text not null references model_versions,
  target_id target_id not null,
  eval_subset text not null,
  common_coverage jsonb not null check (common_coverage ?& array['n_eligible', 'n_candidate', 'n_comparator', 'n_common']),
  metrics jsonb not null,
  n_independent_days int not null check (n_independent_days >= 0),
  n_event_clusters int not null check (n_event_clusters >= 0),
  gate_config_version text not null,
  gate_result gate_result not null,
  failed_conditions text[] not null default '{}',
  created_at timestamptz not null default now(),
  check (gate_result <> 'pass' or cardinality(failed_conditions) = 0)
);
create index model_evaluations_candidate_idx on model_evaluations (candidate_model_version_id, created_at desc);

create table model_deployments (
  deployment_id text primary key check (deployment_id ~ '^dep_'),
  target_id target_id not null,
  scope jsonb not null,
  from_model_version_id text references model_versions,
  to_model_version_id text not null references model_versions,
  approved_by text not null,
  approval_note text not null,
  effective_at timestamptz not null,
  audience audience not null default 'internal',
  slices jsonb,
  state deployment_state not null default 'active',
  rollback_reason text,
  check (state <> 'rolled_back' or rollback_reason is not null)
);
create unique index model_deployments_one_active on model_deployments (target_id) where state = 'active';

create table model_review_events (
  review_event_id text primary key check (review_event_id ~ '^mre_'),
  model_version_id text not null references model_versions,
  action review_action not null,
  actor text not null,
  note text,
  evaluation_id text references model_evaluations,
  deployment_id text references model_deployments,
  from_status model_status not null,
  to_status model_status not null,
  at timestamptz not null default now()
);
create index model_review_events_model_idx on model_review_events (model_version_id, at);

create table training_dataset_diffs (
  diff_id text primary key check (diff_id ~ '^dsd_'),
  base_dataset_version_id text not null references training_dataset_versions,
  dataset_version_id text not null references training_dataset_versions,
  counts jsonb not null check (counts ?& array['added', 'removed', 'corrected', 'filtered', 'unfiltered', 'unchanged']),
  by_reason jsonb not null,
  split_changes jsonb not null,
  samples jsonb not null,
  created_at timestamptz not null default now(),
  unique (base_dataset_version_id, dataset_version_id)
);

-- ---------------------------------------------------------------- immutability
create function append_only_guard() returns trigger language plpgsql as $$
begin
  raise exception 'IMMUTABLE: % rows are append-only', tg_table_name using errcode = 'P0001';
end $$;
create trigger model_evaluations_guard before update or delete on model_evaluations
  for each row execute function append_only_guard();
create trigger model_review_events_guard before update or delete on model_review_events
  for each row execute function append_only_guard();
create trigger training_dataset_diffs_guard before update or delete on training_dataset_diffs
  for each row execute function append_only_guard();

-- a deployment's content is fixed; only an active one may move to rolled_back / superseded (once)
create function model_deployments_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'IMMUTABLE: deployment % cannot be deleted', old.deployment_id using errcode = 'P0001';
  end if;
  if (to_jsonb(new) - 'state' - 'rollback_reason') is distinct from (to_jsonb(old) - 'state' - 'rollback_reason')
     or old.state <> 'active' or new.state = 'active' then
    raise exception 'IMMUTABLE: deployment % can only leave the active state once', old.deployment_id
      using errcode = 'P0001';
  end if;
  return new;
end $$;
create trigger model_deployments_guard before update or delete on model_deployments
  for each row execute function model_deployments_guard();

-- ---------------------------------------------------------------- read policies (researcher+)
do $$
declare t text;
begin
  foreach t in array array['model_evaluations', 'model_deployments', 'model_review_events', 'training_dataset_diffs'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('create policy %I on public.%I for select to authenticated using (app_has_role(''researcher''))',
                   t || '_read_researcher', t);
  end loop;
end $$;

-- shadow forecasts paired with the live forecast made at the same point, for scoring: only after both are settled
-- (a settlement exists only once the window has ended), so a shadow forecast never reaches a score early (AC-20)
create view shadow_scored with (security_invoker = true) as
select p.prediction_id as shadow_prediction_id, lp.prediction_id as live_prediction_id, r.model_version_id,
       lr.model_version_id as live_model_version_id, p.security_id, p.target_row_id, sn.session_date,
       p.schedule_slot_id, p.probabilities as shadow_probabilities, lp.probabilities as live_probabilities,
       p.move_quantiles as shadow_move_quantiles, lp.move_quantiles as live_move_quantiles,
       s.outcome_class, s.relative_return_pp, s.settled_at
  from predictions p
  join prediction_runs r on r.run_id = p.run_id
  join predictions lp on lp.prediction_id = p.shadow_of_prediction_id
  join prediction_runs lr on lr.run_id = lp.run_id
  join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
  join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
  join prediction_settlements ls on ls.prediction_id = lp.prediction_id and ls.is_reporting_version
 where p.status = 'settled' and lp.status = 'settled' and s.invalid_reason is null;
grant select on shadow_scored to authenticated;

-- ---------------------------------------------------------------- lifecycle functions (MP §2.2; DC §5)
create or replace function _model_review(p_model text, p_action review_action, p_from model_status, p_to model_status,
    p_note text, p_eval text default null, p_dep text default null) returns text
language plpgsql security definer set search_path = public as $$
declare id text := 'mre_' || replace(gen_random_uuid()::text, '-', '');
begin
  update model_versions set status = p_to where model_version_id = p_model;
  insert into model_review_events (review_event_id, model_version_id, action, actor, note, evaluation_id, deployment_id,
                                   from_status, to_status, at)
  values (id, p_model, p_action, coalesce(app_user_id(), 'service'), p_note, p_eval, p_dep, p_from, p_to, now());
  return id;
end $$;
revoke all on function _model_review(text, review_action, model_status, model_status, text, text, text) from public;

create or replace function shadow_session_count(p_model text) returns int
language sql stable security definer set search_path = public as $$
  select count(distinct sn.session_date)::int
    from predictions p join prediction_runs r on r.run_id = p.run_id
    join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
   where r.model_version_id = p_model and p.shadow_of_prediction_id is not null and p.status = 'settled'
$$;
revoke all on function shadow_session_count(text) from public;
grant execute on function shadow_session_count(text) to authenticated;

-- candidate -> shadow (researcher+): starts running next to the live model at every slot
create or replace function model_enter_shadow(p_model_version_id text, p_note text default null) returns text
language plpgsql security definer set search_path = public as $$
declare st model_status;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  select status into st from model_versions where model_version_id = p_model_version_id for update;
  if st is null then raise exception 'unknown model' using errcode = '22023'; end if;
  if st <> 'candidate' then raise exception 'only a candidate can enter shadow (status %)', st using errcode = '22023'; end if;
  return _model_review(p_model_version_id, 'enter_shadow', st, 'shadow', p_note);
end $$;

-- shadow -> pending_approval (researcher+): needs a passing evaluation that includes the shadow period, against the
-- model that is live now, and at least the evaluation's own minimum of settled shadow sessions (AC-20)
create or replace function model_submit_for_approval(p_model_version_id text, p_evaluation_id text, p_note text default null)
returns text
language plpgsql security definer set search_path = public as $$
declare
  m model_versions%rowtype;
  e model_evaluations%rowtype;
  live text;
  need int;
  have int;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  select * into m from model_versions where model_version_id = p_model_version_id for update;
  if m.model_version_id is null then raise exception 'unknown model' using errcode = '22023'; end if;
  if m.status <> 'shadow' then raise exception 'only a model in shadow can be submitted (status %)', m.status using errcode = '22023'; end if;
  select * into e from model_evaluations where evaluation_id = p_evaluation_id;
  if e.evaluation_id is null or e.candidate_model_version_id <> p_model_version_id then
    raise exception 'evaluation % is not for this model', p_evaluation_id using errcode = '22023';
  end if;
  if e.gate_result <> 'pass' then
    raise exception 'gate not passed: %', array_to_string(e.failed_conditions, ', ') using errcode = '22023';
  end if;
  if position('shadow' in e.eval_subset) = 0 then
    raise exception 'the evaluation must include the shadow period' using errcode = '22023';
  end if;
  select to_model_version_id into live from model_deployments where target_id = m.target_id and state = 'active';
  if live is not null and live <> e.comparator_model_version_id then
    raise exception 'the evaluation compares against %, but % is live', e.comparator_model_version_id, live using errcode = '22023';
  end if;
  need := (e.metrics -> 'gate' ->> 'shadow_sessions_min')::int;
  have := shadow_session_count(p_model_version_id);
  if need is null or have < need then
    raise exception 'shadow_days_lt_%: % settled shadow sessions', coalesce(need, 0), have using errcode = '22023';
  end if;
  return _model_review(p_model_version_id, 'submit', m.status, 'pending_approval', p_note, p_evaluation_id);
end $$;

-- pending_approval -> live (reviewer+, not the submitter when the gate asks for a second person): a new active
-- deployment; the previous one is superseded and its model retired. Published forecasts keep their model ids.
create or replace function model_approve(p_model_version_id text, p_note text, p_audience text default 'internal')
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
  select * into prev from model_deployments where target_id = m.target_id and state = 'active' for update;
  if prev.deployment_id is not null then
    if prev.to_model_version_id <> e.comparator_model_version_id then
      raise exception 'the live model changed since the evaluation; evaluate again' using errcode = '22023';
    end if;
    update model_deployments set state = 'superseded' where deployment_id = prev.deployment_id;
  end if;
  insert into model_deployments (deployment_id, target_id, scope, from_model_version_id, to_model_version_id, approved_by,
                                 approval_note, effective_at, audience, state)
  values (dep, m.target_id, coalesce(m.scope, '{}'::jsonb), prev.to_model_version_id, p_model_version_id,
          app_user_id(), p_note, now(), p_audience::audience, 'active');
  if prev.deployment_id is not null then
    perform _model_review(prev.to_model_version_id, 'retire', 'live', 'retired', 'superseded by ' || dep, null, dep);
  end if;
  perform _model_review(p_model_version_id, 'approve', 'pending_approval', 'live', p_note, e.evaluation_id, dep);
  return dep;
end $$;

-- shadow / pending_approval -> rejected (reviewer+)
create or replace function model_reject(p_model_version_id text, p_note text) returns text
language plpgsql security definer set search_path = public as $$
declare st model_status;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  select status into st from model_versions where model_version_id = p_model_version_id for update;
  if st is null or st not in ('candidate', 'shadow', 'pending_approval') then
    raise exception 'model cannot be rejected (status %)', st using errcode = '22023';
  end if;
  return _model_review(p_model_version_id, 'reject', st, 'rejected', p_note);
end $$;

-- roll an active deployment back (reviewer+): it becomes rolled_back with the reason, its model rolled_back, and the
-- model it replaced is live again through a new deployment. Nothing already published changes (AC-22).
create or replace function deployment_rollback(p_deployment_id text, p_reason text) returns text
language plpgsql security definer set search_path = public as $$
declare
  d model_deployments%rowtype;
  dep text;
begin
  if not app_has_role('reviewer') then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(btrim(p_reason), '') = '' then raise exception 'a reason is required' using errcode = '22023'; end if;
  select * into d from model_deployments where deployment_id = p_deployment_id for update;
  if d.deployment_id is null or d.state <> 'active' then
    raise exception 'only the active deployment can be rolled back' using errcode = '22023';
  end if;
  update model_deployments set state = 'rolled_back', rollback_reason = p_reason where deployment_id = p_deployment_id;
  perform _model_review(d.to_model_version_id, 'rollback', 'live', 'rolled_back', p_reason, null, p_deployment_id);
  if d.from_model_version_id is null then
    return null;  -- nothing to go back to: no model is live for the target (forecasts stay internal)
  end if;
  dep := 'dep_' || replace(gen_random_uuid()::text, '-', '');
  insert into model_deployments (deployment_id, target_id, scope, from_model_version_id, to_model_version_id, approved_by,
                                 approval_note, effective_at, audience, state)
  values (dep, d.target_id, d.scope, d.to_model_version_id, d.from_model_version_id, app_user_id(),
          'rollback of ' || p_deployment_id || ': ' || p_reason, now(), d.audience, 'active');
  perform _model_review(d.from_model_version_id, 'rollback',
                        (select status from model_versions where model_version_id = d.from_model_version_id), 'live',
                        'restored by rollback of ' || p_deployment_id, null, dep);
  return dep;
end $$;

-- POST /api/admin/training-runs: queue a training job (researcher+); the same dataset + recipe within a minute is the
-- same job. The worker's `train` handler runs sr.train.train.run_training (idempotent on its own inputs as well).
create or replace function request_training_run(p_dataset_version_id text, p_recipe text default 'market_logit')
returns table (job_id text, created boolean)
language plpgsql security definer set search_path = public as $$
declare
  k text := 'train|' || p_dataset_version_id || '|' || p_recipe || '|' || to_char(date_trunc('minute', now()), 'YYYY-MM-DD"T"HH24:MI');
  jid text := 'job_' || replace(gen_random_uuid()::text, '-', '');
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  if p_recipe not in ('market_logit', 'market_event_logit', 'gbdt_direction', 'market_sector', 'market_sector_company') then
    raise exception 'unknown recipe %', p_recipe using errcode = '22023';
  end if;
  if not exists (select 1 from training_dataset_versions where dataset_version_id = p_dataset_version_id) then
    raise exception 'unknown dataset version' using errcode = '22023';
  end if;
  insert into jobs (job_id, job_type, payload, idempotency_key, run_after)
  values (jid, 'train', jsonb_build_object('dataset_version_id', p_dataset_version_id, 'recipe', p_recipe,
                                          'requested_by', app_user_id()), k, now())
  on conflict (idempotency_key) do nothing;
  if found then return query select jid, true; end if;
  return query select j.job_id, false from jobs j where j.idempotency_key = k;
end $$;

do $$
declare f text;
begin
  foreach f in array array['request_training_run(text, text)', 'model_enter_shadow(text, text)', 'model_submit_for_approval(text, text, text)',
                           'model_approve(text, text, text)', 'model_reject(text, text)', 'deployment_rollback(text, text)'] loop
    execute format('revoke all on function %s from public', f);
    execute format('grant execute on function %s to authenticated', f);
  end loop;
end $$;
