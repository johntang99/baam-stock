import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { TrainForm } from "@/components/AdminActions";
import { attempt, Empty, Failed } from "@/components/States";
import { RECIPES } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// 训练任务列表 + 手动触发 (DC §6 GET/POST /api/admin/training-runs)
export default async function Runs({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/runs");
  if (no) return no;
  const r = await attempt(async () => ({ runs: await db.trainingRuns(100), ds: await db.datasets() }));
  return (
    <main>
      <h1>训练任务</h1>
      <AdminNav current="/admin/runs" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/runs" />
      ) : (
        <>
          <TrainForm datasets={r.data.ds.map((d) => d.dataset_version_id)} recipes={RECIPES} />
          {r.data.runs.length === 0 ? (
            <Empty>还没有训练任务。</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="runs-table">
                <thead>
                  <tr>
                    <th>任务</th>
                    <th>数据集</th>
                    <th>触发</th>
                    <th>状态</th>
                    <th>阶段</th>
                    <th>开始</th>
                    <th>错误</th>
                  </tr>
                </thead>
                <tbody>
                  {r.data.runs.map((t) => (
                    <tr key={t.training_run_id}>
                      <td>
                        <Link href={`/admin/runs/${t.training_run_id}`}>{t.training_run_id}</Link>
                      </td>
                      <td>{t.dataset_version_id}</td>
                      <td>{t.trigger}</td>
                      <td>
                        <span className={`badge ${t.status === "completed" ? "ok" : t.status === "failed" ? "bad" : ""}`}>{t.status}</span>
                      </td>
                      <td>{t.stage ?? "—"}</td>
                      <td>{etDateTime(t.started_at)}</td>
                      <td className="muted">{(t.error as { message?: string } | null)?.message ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </main>
  );
}
