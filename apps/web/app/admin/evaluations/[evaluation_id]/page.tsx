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
  ["hit_rate", "命中率", true],
  ["brier", "Brier（越低越好）", false],
  ["log_loss", "log loss（越低越好）", false],
  ["brier_skill_score", "BSS（对 class_frequency）", false],
  ["pinball_loss", "pinball loss（越低越好）", false],
  ["interval_coverage_p80", "80% 区间覆盖率", true],
  ["interval_coverage_p90", "90% 区间覆盖率", true],
  ["interval_width_p80", "80% 区间宽度（pp）", false],
  ["interval_width_p90", "90% 区间宽度（pp）", false],
];

// 验证总览 (MP §2.2; DP 3.04; DC model_evaluations): metrics on the COMMON rows with paired differences and CIs,
// coverage per model, independent days / event clusters, gate result with each failed condition in words,
// calibration curves, confusion matrices and group breakdowns.
export default async function Evaluation({ params, searchParams }: { params: Promise<{ evaluation_id: string }>; searchParams: SearchParams }) {
  const { evaluation_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, `/admin/evaluations/${evaluation_id}`);
  if (no) return no;
  const r = await attempt(() => db.evaluation(evaluation_id));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/evaluations/${evaluation_id}`} />;
  if (!r.data) return <Empty>没有这个评估。</Empty>;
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
      <h1>验证总览</h1>
      <AdminNav current="/admin/evaluations" />
      <p>
        候选 <strong>{e.candidate_model_version_id}</strong> vs 对照 <strong>{e.comparator_model_version_id}</strong> · {e.target_id} · 样本 {e.eval_subset} ·{" "}
        {etDateTime(e.created_at)}
      </p>
      <section className={`banner ${e.gate_result === "pass" ? "" : "warn"}`} data-testid="gate">
        <strong>
          门槛 {e.gate_config_version}：{label(GATE_LABEL, e.gate_result)}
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
        <p className="muted">达标只允许研究员提交审批；上线必须由审核人手动批准。</p>
      </section>
      <h2>覆盖与样本</h2>
      <p data-testid="coverage">
        合格 {cov.n_eligible} · 候选覆盖 {cov.n_candidate}（{pct(coverage?.candidate)}）· 对照覆盖 {cov.n_comparator}（{pct(coverage?.comparator)}）· 共同{" "}
        <strong>{cov.n_common}</strong> · 独立交易日 {e.n_independent_days}（留出 {gate.holdout_days ?? "—"} / 影子 {gate.shadow_days ?? "—"}）· 事件簇 {e.n_event_clusters}
      </p>
      <p className="muted">以下指标只在共同样本上比较；各自覆盖范围上的命中率不能直接比较。</p>
      <div className="table-wrap">
        <table data-testid="metrics-table">
          <thead>
            <tr>
              <th>指标</th>
              <th>候选</th>
              <th>对照</th>
              <th>配对差（候选 − 对照）</th>
              <th>95% CI（交易日 / 事件簇分块 bootstrap）</th>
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
                    {p.reference_brier !== undefined && <span className="muted"> · 参照 Brier {num(p.reference_brier)}</span>}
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
          区间宽度对 har_vol：{num(wide.over_pct, 1)}% {wide.too_wide && <span className="badge warn">区间过宽</span>}
        </p>
      )}
      {cal && (
        <>
          <h2>校准</h2>
          <ReliabilityChart candidate={cal.candidate} comparator={cal.comparator} />
        </>
      )}
      {conf && (
        <>
          <h2>混淆矩阵（行 = 实际，列 = 预测）</h2>
          <div className="compare">
            {(["candidate", "comparator"] as const).map((who) => (
              <div key={who} className="table-wrap">
                <table data-testid={`confusion-${who}`}>
                  <caption>{who === "candidate" ? "候选" : "对照"}</caption>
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
          <h2>分组拆解</h2>
          <div className="table-wrap">
            <table data-testid="groups-table">
              <thead>
                <tr>
                  <th>分组</th>
                  <th>n</th>
                  <th>Brier 候选</th>
                  <th>Brier 对照</th>
                  <th>配对差</th>
                  <th>命中率 候选 / 对照</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(groups).map(([k, g]) => (
                  <tr key={k} data-testid={`group-${k}`}>
                    <td>
                      {k} {gate.degraded_groups?.includes(k) && <span className="badge bad">退化</span>}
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
