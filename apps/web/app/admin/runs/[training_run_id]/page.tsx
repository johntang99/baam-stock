import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { LAYERS_LABEL, MODEL_STATUS_LABEL } from "@/lib/data/admin-types";
import { ci, denied, num } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const ORDER = ["train", "calibration", "validation", "holdout", "shadow"];

// Run detail: stage, error, metrics by split (group all) and registered models (DC training_runs / training_run_metrics)
export default async function Run({ params, searchParams }: { params: Promise<{ training_run_id: string }>; searchParams: SearchParams }) {
  const { training_run_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, `/admin/runs/${training_run_id}`);
  if (no) return no;
  const r = await attempt(() => db.trainingRun(training_run_id));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/runs/${training_run_id}`} />;
  if (!r.data) return <Empty>No such training run.</Empty>;
  const { run, metrics, models } = r.data;
  const groups = [...new Set(metrics.map((m) => m.group_key))];
  const group = groups.includes("all") ? "all" : groups[0];
  const rows = metrics.filter((m) => m.group_key === group).sort((a, b) => ORDER.indexOf(a.subset) - ORDER.indexOf(b.subset));
  return (
    <main>
      <h1>Training run {run.training_run_id} <span className="zh" lang="zh-CN">训练任务</span></h1>
      <AdminNav current="/admin/runs" />
      <p data-testid="run-status">
        Status <span className={`badge ${run.status === "completed" ? "ok" : run.status === "failed" ? "bad" : ""}`}>{run.status}</span> · stage {run.stage ?? "—"} · dataset{" "}
        <Link href={`/admin/datasets/${run.dataset_version_id}`}>{run.dataset_version_id}</Link> · seed {run.random_seed} · started {etDateTime(run.started_at)} · finished{" "}
        {etDateTime(run.finished_at)}
      </p>
      {run.error && <p className="error">Error: {(run.error as { code?: string; message?: string }).code} — {(run.error as { message?: string }).message}</p>}
      <h2>Metrics ({group})</h2>
      {rows.length === 0 ? (
        <Empty>No metrics recorded.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="run-metrics">
            <thead>
              <tr>
                <th>Split</th>
                <th>Metric</th>
                <th>Reference</th>
                <th>Value</th>
                <th>95% CI</th>
                <th>n</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.seq}>
                  <td>{m.subset}</td>
                  <td>{m.metric}</td>
                  <td>{m.reference_model ?? "—"}</td>
                  <td className="num">{num(Number(m.value))}</td>
                  <td className="num">{m.ci95_low == null ? "—" : ci([Number(m.ci95_low), Number(m.ci95_high)])}</td>
                  <td className="num">{m.denominator ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Registered models</h2>
      <ul data-testid="run-models">
        {models.map((m) => (
          <li key={m.model_version_id}>
            <Link href={`/admin/models?a=${m.model_version_id}`}>{m.model_version_id}</Link> · {m.model_family} · {label(LAYERS_LABEL, m.param_layers)} ·{" "}
            {label(MODEL_STATUS_LABEL, m.status)}
          </li>
        ))}
      </ul>
    </main>
  );
}
