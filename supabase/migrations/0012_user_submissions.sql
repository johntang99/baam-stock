-- 0012 · User submissions and supplement runs (DP 2.27-2.29; D-47, D-48; MP §7.2; contract-0.7.7; OQ-71).
-- * data_source_kind gains user_submission (the source row is seeded: src_user_submission).
-- * user_submissions: readable by the submitter and researchers+.
-- * submit_user_submission(): the page's only write for a submission; idempotent; queues verification.
-- * request_supplement_run(): "继续分析" — an incremental supplement run on top of the latest live run; one per user
--   per security per 2 minutes (a repeat returns the same run); restricted submissions cannot continue.
-- * Supplement results (snapshot, prediction runs, predictions, analysis versions) are visible to the requester and
--   researchers+ only, until every submission it used is verified (visibility = shared).

alter type data_source_kind add value if not exists 'user_submission';

-- ---------------------------------------------------------------- read policies
grant select on user_submissions to authenticated;
create policy user_submissions_read on user_submissions for select to authenticated using (
  app_has_role('researcher') or (app_has_role('viewer') and submitted_by = app_user_id()));

create or replace function supplement_visible(p_run_id text) returns boolean
language sql stable security definer set search_path = public as $$
  select app_has_role('researcher') or exists (
    select 1 from pipeline_runs r
     where r.pipeline_run_id = p_run_id and app_has_role('viewer')
       and (r.requested_by = app_user_id()
            or (cardinality(r.submission_ids) > 0
                and not exists (select 1 from user_submissions s
                                 where s.submission_id = any(r.submission_ids) and s.visibility <> 'shared'))))
$$;
revoke all on function supplement_visible(text) from public;
grant execute on function supplement_visible(text) to authenticated;

drop policy predictions_read on predictions;
create policy predictions_read on predictions for select to authenticated using (
  (app_has_role('researcher') or (app_has_role('viewer') and display_tier in ('validated_public', 'scenario_only')))
  and (sampling_rule <> 'user_supplement'
       or supplement_visible((select r.trigger_ref from prediction_runs r where r.run_id = predictions.run_id))));

drop policy security_state_snapshots_read_viewer on security_state_snapshots;
create policy security_state_snapshots_read_viewer on security_state_snapshots for select to authenticated using (
  app_has_role('viewer') and (trigger_type <> 'user_supplement' or supplement_visible(trigger_ref)));

drop policy prediction_runs_read_viewer on prediction_runs;
create policy prediction_runs_read_viewer on prediction_runs for select to authenticated using (
  app_has_role('viewer') and (trigger_type <> 'user_supplement' or supplement_visible(trigger_ref)));

drop policy event_analysis_versions_read_viewer on event_analysis_versions;
create policy event_analysis_versions_read_viewer on event_analysis_versions for select to authenticated using (
  app_has_role('viewer') and (model_versions ->> 'supplement_run_id' is null
                              or supplement_visible(model_versions ->> 'supplement_run_id')));

-- ---------------------------------------------------------------- submit (D-47; AC-59)
create or replace function submit_user_submission(p_security_id text, p_input_kind text, p_url text default null,
    p_text text default null, p_user_categories text[] default '{}', p_user_note text default null)
returns table (submission_id text, created boolean, status text)
language plpgsql security definer set search_path = public as $$
declare
  uid text := app_user_id();
  sid text;
  st text;
  t timestamptz := now();
begin
  if not app_has_role('viewer') or uid is null then raise exception 'not allowed' using errcode = '42501'; end if;
  if not exists (select 1 from securities where security_id = p_security_id and coverage_tier in ('pilot', 'batch2')) then
    raise exception 'unknown or non-covered security' using errcode = '22023';
  end if;
  if p_input_kind = 'file' then
    raise exception 'file uploads are not available yet; submit a link or text' using errcode = '22023';
  elsif p_input_kind = 'link' then
    if p_url is null or p_url !~* '^https?://[^\s/]+' or length(p_url) > 2048 or p_text is not null then
      raise exception 'a link needs one http(s) URL (at most 2048 characters)' using errcode = '22023';
    end if;
  elsif p_input_kind = 'text' then
    if p_text is null or length(btrim(p_text)) = 0 or length(p_text) > 20000 or p_url is not null then
      raise exception 'text must be 1-20000 characters' using errcode = '22023';
    end if;
  else
    raise exception 'input_kind must be link or text' using errcode = '22023';
  end if;
  if length(coalesce(p_user_note, '')) > 2000 then raise exception 'note too long' using errcode = '22023'; end if;
  if exists (select 1 from unnest(coalesce(p_user_categories, '{}')) c(v)
              where v not in (select unnest(enum_range(null::collection_category))::text)) then
    raise exception 'unknown category' using errcode = '22023';
  end if;
  -- idempotent: the same user re-submitting the same URL / text gets the original submission back (DC)
  select s.submission_id, s.status::text into sid, st from user_submissions s
   where s.submitted_by = uid and ((p_input_kind = 'link' and s.url = p_url)
         or (p_input_kind = 'text' and s.text is not null and md5(s.text) = md5(p_text) and p_security_id = any(s.security_ids)))
   order by s.submitted_at limit 1;
  if sid is not null then return query select sid, false, st; return; end if;
  if (select count(*) from user_submissions s where s.submitted_by = uid and s.submitted_at > t - interval '10 minutes') >= 20 then
    raise exception 'too many submissions; try again in a few minutes' using errcode = '22023';
  end if;
  sid := 'sub_' || upper(replace(gen_random_uuid()::text, '-', ''));
  insert into user_submissions (submission_id, submitted_by, security_ids, input_kind, url, text, user_note,
                                user_categories, submitted_at, status)
  values (sid, uid, array[p_security_id], p_input_kind::submission_input_kind, p_url, p_text, p_user_note,
          coalesce(p_user_categories, '{}'), t, 'received');
  insert into jobs (job_id, job_type, payload, idempotency_key, run_after)
  values ('job_' || upper(replace(gen_random_uuid()::text, '-', '')), 'ingest_doc',
          jsonb_build_object('submission_id', sid), 'verify_submission|' || sid, t);
  return query select sid, true, 'received'::text;
end $$;

-- ---------------------------------------------------------------- continue analysis (D-48; AC-61)
create or replace function request_supplement_run(p_security_id text, p_submission_ids text[], p_force boolean default false)
returns table (pipeline_run_id text, created boolean)
language plpgsql security definer set search_path = public as $$
declare
  uid text := app_user_id();
  t timestamptz := now();
  every_s int := 120;  -- config/submissions.yaml limits.supplement_every_s
  base pipeline_runs%rowtype;
  rid text;
  k text;
  bad text;
begin
  if not app_has_role('viewer') or uid is null then raise exception 'not allowed' using errcode = '42501'; end if;
  if coalesce(cardinality(p_submission_ids), 0) = 0 then raise exception 'submissions required' using errcode = '22023'; end if;
  if exists (select 1 from unnest(p_submission_ids) x(id) left join user_submissions s on s.submission_id = x.id
              where s.submission_id is null or not (p_security_id = any(s.security_ids))
                 or not (s.submitted_by = uid or app_has_role('researcher'))) then
    raise exception 'unknown submission' using errcode = '22023';
  end if;
  select string_agg(s.submission_id || ':' || s.status, ', ') into bad from user_submissions s
   where s.submission_id = any(p_submission_ids)
     and (s.status in ('received', 'fetching', 'verifying', 'rejected_restricted')
          or (s.status = 'duplicate' and not p_force));
  if bad is not null then
    raise exception 'cannot continue with %', bad using errcode = '22023';  -- pending, restricted, or duplicate
  end if;
  -- rate limit + idempotency: one supplement run per user per security per 2 minutes
  select r.pipeline_run_id into rid from pipeline_runs r
   where r.requested_by = uid and r.mode = 'supplement' and p_security_id = any(r.security_ids)
     and r.as_of > t - make_interval(secs => every_s) and r.status not in ('failed', 'cancelled')
   order by r.as_of desc limit 1;
  if rid is not null then return query select rid, false; return; end if;
  select * into base from pipeline_runs r
   where p_security_id = any(r.security_ids) and r.mode = 'live' and r.status in ('succeeded', 'partial')
   order by r.as_of desc limit 1;
  if not found then
    raise exception 'no finished live run for % to supplement; run it once first', p_security_id using errcode = '22023';
  end if;
  k := pipeline_idempotency_key(array[p_security_id], base.target_ids::text[], t, 'supplement', uid);
  rid := 'pr_' || upper(replace(gen_random_uuid()::text, '-', ''));
  insert into pipeline_runs (pipeline_run_id, security_ids, target_ids, trigger_type, requested_by, mode, base_run_id,
                             submission_ids, as_of, status, reuse_policy, sla_ms, idempotency_key)
  values (rid, array[p_security_id], base.target_ids, 'user_supplement', uid, 'supplement', base.pipeline_run_id,
          p_submission_ids, t, 'queued', 'force_recompute', 30000, k);
  update user_submissions set supplement_run_id = rid where submission_id = any(p_submission_ids);
  insert into jobs (job_id, job_type, pipeline_run_id, payload, idempotency_key, run_after)
  values ('job_' || upper(replace(gen_random_uuid()::text, '-', '')), 'pipeline_step', rid,
          jsonb_build_object('pipeline_run_id', rid), 'pipeline|' || rid, t);
  return query select rid, true;
end $$;

revoke all on function submit_user_submission(text, text, text, text, text[], text),
  request_supplement_run(text, text[], boolean) from public;
grant execute on function submit_user_submission(text, text, text, text, text[], text),
  request_supplement_run(text, text[], boolean) to authenticated;
