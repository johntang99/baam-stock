import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Dataset snapshots; each version can be diffed against its parent or any version (DP 3.01)
export default async function Datasets({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/datasets");
  if (no) return no;
  const r = await attempt(() => db.datasets());
  return (
    <main>
      <h1>Dataset snapshots <span className="zh" lang="zh-CN">数据快照</span></h1>
      <AdminNav current="/admin/datasets" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/datasets" />
      ) : r.data.length === 0 ? (
        <Empty>No dataset versions yet.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="datasets-table">
            <thead>
              <tr>
                <th>Version</th>
                <th>Target</th>
                <th>Time range</th>
                <th>Rows</th>
                <th>Trading days</th>
                <th>Event clusters</th>
                <th>Availability check</th>
                <th>Built</th>
                <th>Diff</th>
              </tr>
            </thead>
            <tbody>
              {r.data.map((d) => {
                const tr = d.time_range as { start?: string; end?: string };
                return (
                  <tr key={d.dataset_version_id}>
                    <td>{d.dataset_version_id}</td>
                    <td>{d.target_id}</td>
                    <td>
                      {tr.start} → {tr.end}
                    </td>
                    <td className="num">{d.n_rows.toLocaleString()}</td>
                    <td className="num">{d.n_trading_days}</td>
                    <td className="num">{d.n_event_clusters}</td>
                    <td>{d.availability_check_passed ? <span className="badge ok">Passed</span> : <span className="badge bad">Failed</span>}</td>
                    <td>{etDateTime(d.created_at)}</td>
                    <td>
                      {d.parent_dataset_version_id ? (
                        <Link href={`/admin/datasets/${d.dataset_version_id}`} data-testid={`compare-${d.dataset_version_id}`}>
                          Diff vs previous
                        </Link>
                      ) : (
                        <span className="muted">First version</span>
                      )}
                    </td>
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
