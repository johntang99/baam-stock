-- 0022 · English alert text for a manual onboarding block (OQ-91; user go-ahead 2026-12-03).
-- Redefines block_onboarding (0008) with the same signature, checks and writes; only the alert message changes from
-- "<TICKER> 接入受阻：<reason>" to "<TICKER> onboarding blocked: <reason>", matching the worker's automatic block
-- (sr/onboarding/workflow.py). No table, column, enum or contract change; existing alerts keep their wording.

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
  values (onb_new_id('alert'), 'warning', 'onboarding_blocked', p_id, now(), r.ticker || ' onboarding blocked: ' || p_reason);
end $$;
