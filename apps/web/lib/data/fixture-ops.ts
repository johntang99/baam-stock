// Fixture operations data (SYNTHETIC): source health, jobs and alerts for the ops pages and e2e tests.
import type { Alerts, DataSourceHealth, Jobs } from "contracts";

import { DataError, ROLE_RANK } from "./types.ts";
import type { Viewer } from "./types.ts";

export interface OpsStore {
  health: DataSourceHealth[];
  jobs: Jobs[];
  alerts: Alerts[];
}

export function buildOps(): OpsStore {
  const t = "2026-12-01T15:20:00.000Z";
  const h = (source_id: string, status: DataSourceHealth["status"], last: string | null, p95: number | null, err: number | null, note: string | null) =>
    ({ source_id, checked_at: t, status, latency_p50_ms: p95 ? p95 / 2 : null, latency_p95_ms: p95, last_success_at: last,
       error_rate_1h: err, license_scope: "public", verification_status: "proposed", note }) as DataSourceHealth;
  const j = (job_id: string, job_type: string, status: string, attempts: number, last_error: string | null) =>
    ({ job_id, job_type, status, attempts, max_attempts: 5, payload: {}, idempotency_key: job_id, run_after: t, last_error }) as unknown as Jobs;
  return {
    health: [
      h("src_company_ir", "healthy", "2026-12-01T15:19:30.000Z", 820, 0, null),
      h("src_federal_register", "degraded", "2026-12-01T15:16:00.000Z", 2100, 0.25, "HTTP 503 (synthetic)"),
      h("src_fixture_synthetic", "healthy", "2026-12-01T15:19:59.800Z", 237, null, null),
      h("src_sec_edgar", "down", "2026-12-01T15:03:10.000Z", null, 1, "ConnectionError: source unreachable (synthetic)"),
    ],
    jobs: [
      j("job_FIXTURE_A", "build_snapshot", "succeeded", 1, null),
      j("job_FIXTURE_B", "settle_due", "retry_wait", 2, "no_sync_end_quote yet (synthetic)"),
      j("job_FIXTURE_C", "pipeline_step", "dead", 5, "RuntimeError: model server unavailable (synthetic)"),
      j("job_FIXTURE_D", "analyze_event", "queued", 0, null),
    ],
    alerts: [
      { alert_id: "alert_FIXTURE1", severity: "critical", kind: "source_down", ref: "src_sec_edgar", opened_at: "2026-12-01T15:18:10.000Z",
        message: "src_sec_edgar down for 16 minutes (≥ 15 minutes)", acknowledged_by: null, resolved_at: null } as Alerts,
      { alert_id: "alert_FIXTURE2", severity: "warning", kind: "source_down", ref: "src_sec_edgar", opened_at: "2026-12-01T15:08:10.000Z",
        message: "src_sec_edgar has had no success for 5 minutes", acknowledged_by: null, resolved_at: null } as Alerts,
      { alert_id: "alert_FIXTURE3", severity: "warning", kind: "pipeline_failed", ref: "job_FIXTURE_C", opened_at: "2026-12-01T14:40:00.000Z",
        message: "job pipeline_step dead after 5 attempts (synthetic)", acknowledged_by: null, resolved_at: null } as Alerts,
      { alert_id: "alert_FIXTURE4", severity: "warning", kind: "quote_stale", ref: "src_fixture_synthetic", opened_at: "2026-12-01T14:00:00.000Z",
        message: "No new quotes for 5 minutes (recovered)", acknowledged_by: "fixture-researcher", resolved_at: "2026-12-01T14:02:10.000Z" } as Alerts,
    ],
  };
}

export function ack(s: OpsStore, viewer: Viewer, id: string): { acknowledged_at: string | null } {
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) throw new DataError("forbidden", "researcher or above");
  const a = s.alerts.find((x) => x.alert_id === id);
  if (!a) throw new DataError("invalid", `unknown alert ${id}`);
  const r = a as Alerts & { acknowledged_at?: string | null };
  if (!r.acknowledged_by) {
    r.acknowledged_by = viewer.userId;
    r.acknowledged_at = new Date().toISOString();
  }
  return { acknowledged_at: r.acknowledged_at ?? null };
}

export function requeue(s: OpsStore, viewer: Viewer, id: string): { status: string } {
  if (ROLE_RANK[viewer.role] < ROLE_RANK.admin) throw new DataError("forbidden", "only admin may requeue");
  const j = s.jobs.find((x) => x.job_id === id);
  if (!j) throw new DataError("invalid", `unknown job ${id}`);
  if (j.status !== "dead") return { status: j.status };
  Object.assign(j, { status: "queued", attempts: 0, last_error: `${j.last_error ?? ""} | requeued by ${viewer.userId}` });
  return { status: "queued" };
}
