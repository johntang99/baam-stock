-- 0009 · Operations: alert acknowledgement trail and dead-letter requeue (DP 2.11-2.12; DC §3.10, §6; AC-36;
-- contract-0.7.5 append-only: alerts.acknowledged_at). Page writes go through the checked functions below.

alter table alerts add column if not exists acknowledged_at timestamptz;
alter table alerts add constraint alerts_ack_pair check ((acknowledged_by is null) = (acknowledged_at is null));
create index if not exists alerts_open on alerts (kind, ref) where resolved_at is null;

-- AC-36 "告警可确认并留痕": who and when; a second acknowledgement does not overwrite the first
create or replace function ack_alert(p_alert_id text) returns timestamptz
language plpgsql security definer set search_path = public as $$
declare t timestamptz;
begin
  if not app_has_role('researcher') then raise exception 'not allowed' using errcode = '42501'; end if;
  update alerts set acknowledged_by = app_user_id(), acknowledged_at = now()
   where alert_id = p_alert_id and acknowledged_by is null
  returning acknowledged_at into t;
  if t is null then
    select acknowledged_at into t from alerts where alert_id = p_alert_id;
    if not found then raise exception 'unknown alert %', p_alert_id using errcode = '22023'; end if;
  end if;
  return t;
end $$;

-- Runbook worker-crash / settlement-backlog: an admin puts a dead job back in the queue (attempts reset; the old
-- error is kept in last_error with who requeued it)
create or replace function requeue_dead_job(p_job_id text) returns text
language plpgsql security definer set search_path = public as $$
declare s job_status;
begin
  if not app_has_role('admin') then raise exception 'only admin may requeue' using errcode = '42501'; end if;
  select status into s from jobs where job_id = p_job_id for update;
  if not found then raise exception 'unknown job %', p_job_id using errcode = '22023'; end if;
  if s <> 'dead' then return s::text; end if;
  update jobs set status = 'queued', attempts = 0, run_after = now(), locked_by = null, locked_at = null,
         last_error = coalesce(last_error, '') || ' | requeued by ' || app_user_id() || ' at ' || now()::text
   where job_id = p_job_id;
  return 'queued';
end $$;

revoke all on function ack_alert(text), requeue_dead_job(text) from public;
grant execute on function ack_alert(text), requeue_dead_job(text) to authenticated;

do $$
begin
  if exists (select from pg_publication where pubname = 'supabase_realtime') then
    alter publication supabase_realtime add table alerts;
  end if;
end $$;
