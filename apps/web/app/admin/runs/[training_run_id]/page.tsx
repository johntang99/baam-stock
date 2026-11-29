import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { LAYERS_LABEL, MODEL_STATUS_LABEL } from "@/lib/data/admin-types";
import { ci, denied, num } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const ORDER = ["train", "calibration", "validation", "holdout", "shadow"];

// 任务详情：阶段、错误、按子集的指标（group all）与注册的模型 (DC training_runs / training_run_metrics)
export default async function Run({ params, searchParams }: { params: Promise<{ training_run_id: string }>; searchParams: SearchParams }) {
  const { training_run_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, `/admin/runs/${training_run_id}`);
  if (no) return no;
  const r = await attempt(() => db.trainingRun(training_run_id));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/runs/${training_run_id}`} />;
  if (!r.data) return <Empty>没有这个训练任务。</Empty>;
  const { run, metrics, models } = r.data;
  const groups = [...new Set(metrics.map((m) => m.group_key))];
  const group = groups.includes("all") ? "all" : groups[0];
  const rows = metrics.filter((m) => m.group_key === group).sort((a, b) => ORDER.indexOf(a.subset) - ORDER.indexOf(b.subset));
  return (
    <main>
      <h1>训练任务 {run.training_run_id}</h1>
      <AdminNav current="/admin/runs" />
      <p data-testid="run-status">
        状态 <span className={`badge ${run.status === "completed" ? "ok" : run.status === "failed" ? "bad" : ""}`}>{run.status}</span> · 阶段 {run.stage ?? "—"} · 数据集{" "}
        <Link href={`/admin/datasets/${run.dataset_version_id}`}>{run.dataset_version_id}</Link> · 种子 {run.random_seed} · 开始 {etDateTime(run.started_at)} · 结束{" "}
        {etDateTime(run.finished_at)}
      </p>
      {run.error && <p className="error">错误：{(run.error as { code?: string; message?: string }).code} — {(run.error as { message?: string }).message}</p>}
      <h2>指标（{group}）</h2>
      {rows.length === 0 ? (
        <Empty>没有记录指标。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="run-metrics">
            <thead>
              <tr>
                <th>子集</th>
                <th>指标</th>
                <th>参照</th>
                <th>值</th>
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
      <h2>注册的模型</h2>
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
