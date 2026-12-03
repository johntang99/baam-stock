import { AdminNav } from "@/components/AdminNav";
import { ReliabilityChart } from "@/components/ReliabilityChart";
import { attempt, Empty, Failed } from "@/components/States";
import { conditionText, GATE_LABEL } from "@/lib/data/admin-types";
import { ci, denied, num, pct } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

type Pair = { candidate?: number; comparator?: number; paired_diff?: number; ci95?: number[]; reference_model?: string; reference_brier?: number };
type Group = { n: number; brier_candidate?: number; brier_comparator?: number; brier_paired_diff?: number; hit_rate_candidate?: number; hit_rate_comparator?: number };

const ROWS: [string, string, boolean][] = [
  ["hit_rate", "Hit rate", true],
  ["brier", "Brier (lower is better)", false],
  ["log_loss", "log loss (lower is better)", false],
  ["brier_skill_score", "BSS (vs class_frequency)", false],
  ["pinball_loss", "pinball loss (lower is better)", false],
  ["interval_coverage_p80", "80% interval coverage", true],
  ["interval_coverage_p90", "90% interval coverage", true],
  ["interval_width_p80", "80% interval width (pp)", false],
  ["interval_width_p90", "90% interval width (pp)", false],
];

// Validation overview (MP §2.2; DP 3.04; DC model_evaluations): metrics on the COMMON rows with paired differences and CIs,
// coverage per model, independent days / event clusters, gate result with each failed condition in words,
// calibration curves, confusion matrices and group breakdowns.
export default async function Evaluation({ params, searchParams }: { params: Promise<{ evaluation_id: string }>; searchParams: SearchParams }) {
  const { evaluation_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, `/admin/evaluations/${evaluation_id}`);
  if (no) return no;
  const r = await attempt(() => db.evaluation(evaluation_id));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/evaluations/${evaluation_id}`} />;
  if (!r.data) return <Empty>No such evaluation.</Empty>;
  const e = r.data.evaluation;
  const m = e.metrics as Record<string, unknown>;
  const cov = e.common_coverage;
  const coverage = m.coverage as { candidate?: number; comparator?: number } | undefined;
  const cal = m.calibration as { candidate: Record<string, never[]>; comparator: Record<string, never[]> } | undefined;
  const conf = m.confusion as { candidate: Record<string, Record<string, number>>; comparator: Record<string, Record<string, number>> } | undefined;
  const groups = (m.groups ?? {}) as Record<string, Group>;
  const gate = (m.gate ?? {}) as { degraded_groups?: string[]; holdout_days?: number; shadow_days?: number };
  const wide = m.interval_width_vs_har as { over_pct?: number; too_wide?: boolean } | undefined;
  return (
    <main>
      <h1>Validation overview <span className="zh" lang="zh-CN">验证总览</span></h1>
      <AdminNav current="/admin/evaluations" />
      <p>
        Candidate <strong>{e.candidate_model_version_id}</strong> vs comparator <strong>{e.comparator_model_version_id}</strong> · {e.target_id} · sample {e.eval_subset} ·{" "}
        {etDateTime(e.created_at)}
      </p>
      <section className={`banner ${e.gate_result === "pass" ? "" : "warn"}`} data-testid="gate">
        <strong>
          Gate {e.gate_config_version}: {label(GATE_LABEL, e.gate_result)}
        </strong>
        {e.failed_conditions.length > 0 && (
          <ul data-testid="failed-conditions">
            {e.failed_conditions.map((c) => (
              <li key={c} data-testid={`cond-${c}`}>
                {conditionText(c)} <code className="muted">{c}</code>
              </li>
            ))}
          </ul>
        )}
        <p className="muted">Passing only lets a researcher submit for approval; going live needs a reviewer to approve manually.</p>
      </section>
      <h2>Coverage and samples</h2>
      <p data-testid="coverage">
        Eligible {cov.n_eligible} · candidate covers {cov.n_candidate} ({pct(coverage?.candidate)}) · comparator covers {cov.n_comparator} ({pct(coverage?.comparator)}) · common{" "}
        <strong>{cov.n_common}</strong> · independent trading days {e.n_independent_days} (holdout {gate.holdout_days ?? "—"} / shadow {gate.shadow_days ?? "—"}) · event clusters {e.n_event_clusters}
      </p>
      <p className="muted">Metrics below compare common samples only; hit rates over each model's own coverage are not directly comparable.</p>
      <div className="table-wrap">
        <table data-testid="metrics-table">
          <thead>
            <tr>
              <th>Metric</th>
              <th>Candidate</th>
              <th>Comparator</th>
              <th>Paired diff (candidate − comparator)</th>
              <th>95% CI (block bootstrap by trading day / event cluster)</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.filter(([k]) => m[k]).map(([k, name, isPct]) => {
              const p = m[k] as Pair;
              const f = isPct ? pct : (v: unknown) => num(v);
              return (
                <tr key={k} data-testid={`metric-${k}`}>
                  <td>
                    {name}
                    {p.reference_brier !== undefined && <span className="muted"> · reference Brier {num(p.reference_brier)}</span>}
                  </td>
                  <td className="num">{f(p.candidate)}</td>
                  <td className="num">{f(p.comparator)}</td>
                  <td className="num">{num(p.paired_diff, 4)}</td>
                  <td className="num">{ci(p.ci95, 4)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {wide && (
        <p data-testid="interval-width-flag">
          Interval width vs har_vol: {num(wide.over_pct, 1)}% {wide.too_wide && <span className="badge warn">Interval too wide</span>}
        </p>
      )}
      {cal && (
        <>
          <h2>Calibration</h2>
          <ReliabilityChart candidate={cal.candidate} comparator={cal.comparator} />
        </>
      )}
      {conf && (
        <>
          <h2>Confusion matrix (rows = actual, columns = forecast)</h2>
          <div className="compare">
            {(["candidate", "comparator"] as const).map((who) => (
              <div key={who} className="table-wrap">
                <table data-testid={`confusion-${who}`}>
                  <caption>{who === "candidate" ? "Candidate" : "Comparator"}</caption>
                  <thead>
                    <tr>
                      <th />
                      {Object.keys(conf[who]).map((c) => (
                        <th key={c}>{c}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(conf[who]).map(([a, row]) => (
                      <tr key={a}>
                        <th>{a}</th>
                        {Object.values(row).map((n, i) => (
                          <td key={i} className="num">
                            {n}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>
        </>
      )}
      {Object.keys(groups).length > 0 && (
        <>
          <h2>Breakdown by group</h2>
          <div className="table-wrap">
            <table data-testid="groups-table">
              <thead>
                <tr>
                  <th>Group</th>
                  <th>n</th>
                  <th>Brier candidate</th>
                  <th>Brier comparator</th>
                  <th>Paired diff</th>
                  <th>Hit rate candidate / comparator</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(groups).map(([k, g]) => (
                  <tr key={k} data-testid={`group-${k}`}>
                    <td>
                      {k} {gate.degraded_groups?.includes(k) && <span className="badge bad">Degraded</span>}
                    </td>
                    <td className="num">{g.n}</td>
                    <td className="num">{num(g.brier_candidate)}</td>
                    <td className="num">{num(g.brier_comparator)}</td>
                    <td className={`num ${(g.brier_paired_diff ?? 0) > 0 ? "down" : "up"}`}>{num(g.brier_paired_diff, 4)}</td>
                    <td className="num">
                      {pct(g.hit_rate_candidate)} / {pct(g.hit_rate_comparator)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </main>
  );
}
