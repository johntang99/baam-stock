import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const STATUS: Record<string, [string, string]> = { healthy: ["Healthy", "ok"], degraded: ["Degraded", "warn"], down: ["Down", "bad"] };

// Data-source health (DP 2.12; DC data_source_health; GET /api/ops/sources).
export default async function Sources({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) return <Failed error={new DataError("forbidden", "researcher+")} retry="/ops/sources" />;
  const r = await attempt(() => db.sourceHealth());
  return (
    <main>
      <h1>
        Data source health <span className="zh" lang="zh-CN">数据源健康</span>
      </h1>
      <p className="muted">Checked every minute. No success for 5 minutes → down with a warning alert; 15 minutes → critical; alerts close automatically on recovery (AC-36).</p>
      {!r.ok ? (
        <Failed error={r.error} retry="/ops/sources" />
      ) : r.data.length === 0 ? (
        <Empty>No health checks yet (written every minute once the live process runs).</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="sources-table">
            <thead>
              <tr>
                <th>Source</th>
                <th>Status</th>
                <th>Last success</th>
                <th>p50 / p95 latency</th>
                <th>1-hour error rate</th>
                <th>License / verification</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {r.data.map((h) => {
                const [label, cls] = STATUS[h.status] ?? [h.status, ""];
                return (
                  <tr key={h.source_id} data-testid={`source-${h.source_id}`} data-status={h.status}>
                    <td>{h.source_id}</td>
                    <td>
                      <span className={`badge ${cls}`}>{label}</span>
                    </td>
                    <td>{etDateTime(h.last_success_at ?? null)}</td>
                    <td>
                      {h.latency_p50_ms ?? "—"} / {h.latency_p95_ms ?? "—"} ms
                    </td>
                    <td>{h.error_rate_1h === null || h.error_rate_1h === undefined ? "—" : `${(h.error_rate_1h * 100).toFixed(0)}%`}</td>
                    <td>
                      {h.license_scope} / {h.verification_status}
                    </td>
                    <td className="muted">{h.note ?? ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
