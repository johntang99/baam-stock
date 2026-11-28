import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const STATUS: Record<string, [string, string]> = { healthy: ["正常", "ok"], degraded: ["降级", "warn"], down: ["中断", "bad"] };

// Data-source health (DP 2.12; DC data_source_health; GET /api/ops/sources).
export default async function Sources({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) return <Failed error={new DataError("forbidden", "researcher+")} retry="/ops/sources" />;
  const r = await attempt(() => db.sourceHealth());
  return (
    <main>
      <h1>数据源健康</h1>
      <p className="muted">每分钟检查一次。5 分钟没有成功 → 中断与 warning 告警；15 分钟 → critical；恢复后告警自动关闭（AC-36）。</p>
      {!r.ok ? (
        <Failed error={r.error} retry="/ops/sources" />
      ) : r.data.length === 0 ? (
        <Empty>还没有健康检查记录（实时进程运行后每分钟写入）。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="sources-table">
            <thead>
              <tr>
                <th>来源</th>
                <th>状态</th>
                <th>最近成功</th>
                <th>p50 / p95 延迟</th>
                <th>1 小时失败率</th>
                <th>授权 / 验证</th>
                <th>备注</th>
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
