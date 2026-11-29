-- 0011 · DP 2.22 (AC-49 P2): the web reads the display-state and snapshot-validity views of 0005. They are
-- security_invoker, so the RLS of predictions / security_state_snapshots still decides which rows a role sees
-- (a viewer never sees an internal_shadow prediction through them). No contract change.
grant select on prediction_display_state, security_snapshot_current to authenticated;
revoke all on function prediction_display_state_at(timestamptz) from public;
revoke all on function security_snapshot_current_at(timestamptz) from public;
grant execute on function prediction_display_state_at(timestamptz), security_snapshot_current_at(timestamptz) to authenticated;
