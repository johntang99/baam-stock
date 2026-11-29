-- 0014 · New-company onboarding stages 6-8: training pool, shadow, approval (DP 3.08-3.09; MP §3 A; D-35, D-36;
-- AC-33; OQ-73). No contract change: functions only.
-- * shadow_session_count_for(model, security): settled shadow sessions of one model for one security.
-- * model_submit_for_approval: unchanged, plus one rule — a model that an onboarding request in stage `shadow` is
--   testing (its model_version_id, or a model listed in its model_eval item) needs the gate's minimum of settled
--   shadow sessions for THAT security, not only across all securities ("影子 ≥ 20 个交易日前无法提交审批").

create or replace function shadow_session_count_for(p_model text, p_security text) returns int
language sql stable security definer set search_path = public as $$
  select count(distinct sn.session_date)::int
    from predictions p join prediction_runs r on r.run_id = p.run_id
    join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
   where r.model_version_id = p_model and p.security_id = p_security
     and p.shadow_of_prediction_id is not null and p.status = 'settled'
$$;
revoke all on function shadow_session_count_for(text, text) from public;
grant execute on function shadow_session_count_for(text, text) to authenticated;

-- the security an open onboarding request (stage shadow) is testing this model for, if any
create or replace function onboarding_security_for_model(p_model text) returns text
language sql stable security definer set search_path = public as $$
  select i.security_id
    from onboarding_requests o
    join security_identifiers i on i.id_type = 'ticker' and i.value = o.ticker and i.valid_to is null
   where o.stage = 'shadow'
     and (o.model_version_id = p_model
          or exists (select 1 from jsonb_array_elements(o.checklist) c
                      where c ->> 'item' = 'model_eval' and coalesce(c -> 'detail' -> 'model_ids', '[]'::jsonb) ? p_model))
   order by o.onboarding_id limit 1
$$;
revoke all on function onboarding_security_for_model(text) from public;
grant execute on function onboarding_security_for_model(text) to authenticated;

create or replace function model_submit_for_approval(p_model_version_id text, p_evaluation_id text, p_note text default null)
returns text
language plpgsql security definer set search_path = public as $$
declare
  m model_versions%rowtype;
  e model_evaluations%rowtype;
  live text;
  need int;
  have int;
  onb_sec text;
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
  onb_sec := onboarding_security_for_model(p_model_version_id);
  if onb_sec is not null then
    have := shadow_session_count_for(p_model_version_id, onb_sec);
    if have < need then
      raise exception 'shadow_days_lt_%: % settled shadow sessions for %', need, have, onb_sec using errcode = '22023';
    end if;
  end if;
  return _model_review(p_model_version_id, 'submit', m.status, 'pending_approval', p_note, p_evaluation_id);
end $$;
