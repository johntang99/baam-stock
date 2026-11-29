import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// 数据快照列表；每个版本可与其上一版（parent）或任意版本对比 (DP 3.01)
export default async function Datasets({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/datasets");
  if (no) return no;
  const r = await attempt(() => db.datasets());
  return (
    <main>
      <h1>数据快照</h1>
      <AdminNav current="/admin/datasets" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/datasets" />
      ) : r.data.length === 0 ? (
        <Empty>还没有数据集版本。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="datasets-table">
            <thead>
              <tr>
                <th>版本</th>
                <th>目标</th>
                <th>时间范围</th>
                <th>行数</th>
                <th>交易日</th>
                <th>事件簇</th>
                <th>可得性检查</th>
                <th>建立</th>
                <th>对比</th>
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
                    <td>{d.availability_check_passed ? <span className="badge ok">通过</span> : <span className="badge bad">未通过</span>}</td>
                    <td>{etDateTime(d.created_at)}</td>
                    <td>
                      {d.parent_dataset_version_id ? (
                        <Link href={`/admin/datasets/${d.dataset_version_id}`} data-testid={`compare-${d.dataset_version_id}`}>
                          对比上一版
                        </Link>
                      ) : (
                        <span className="muted">首版</span>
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
