import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { TrainForm } from "@/components/AdminActions";
import { attempt, Empty, Failed } from "@/components/States";
import { RECIPES } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { etDateTime } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Training runs list + manual trigger (DC §6 GET/POST /api/admin/training-runs)
export default async function Runs({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/runs");
  if (no) return no;
  const r = await attempt(async () => ({ runs: await db.trainingRuns(100), ds: await db.datasets() }));
  return (
    <main>
      <h1>Training runs <span className="zh" lang="zh-CN">训练任务</span></h1>
      <AdminNav current="/admin/runs" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/runs" />
      ) : (
        <>
          <TrainForm datasets={r.data.ds.map((d) => d.dataset_version_id)} recipes={RECIPES} />
          {r.data.runs.length === 0 ? (
            <Empty>No training runs yet.</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="runs-table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Dataset</th>
                    <th>Trigger</th>
                    <th>Status</th>
                    <th>Stage</th>
                    <th>Started</th>
                    <th>Error</th>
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
