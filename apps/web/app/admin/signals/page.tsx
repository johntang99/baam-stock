import { AdminNav } from "@/components/AdminNav";
import { EquityChart } from "@/components/EquityChart";
import { attempt, Empty, Failed } from "@/components/States";
import { ci, denied, num, pct } from "@/lib/admin-page";
import { SIGNAL_STATUS_LABEL } from "@/lib/data/backoffice-types";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const COND: Record<string, string> = {
  excess_return_ci_lower_not_above_0: "Excess return vs peer basket after costs: 95% CI lower bound is not above 0",
  turnover_too_high: "Turnover too high",
  capacity_exceeded: "Insufficient capacity (position exceeds average daily dollar volume cap)",
};
const condText = (c: string) =>
  COND[c] ??
  (c.startsWith("oos_sessions_lt_") ? `Fewer than ${c.split("_").pop()} out-of-sample trading days` : c.startsWith("max_drawdown_gt_") ? "Max drawdown above limit" : c.startsWith("trades_lt_") ? "Too few trades" : c);

// Research admin · trade signals (DP 6.09; roadmap-0.3 §2): versioned definitions, the latest walk-forward backtest with costs and its
// gate, the paper book and the latest signals. Read only — the lifecycle runs through `sr signals` and the database
// functions (a researcher submits, a different reviewer approves). Nothing here sends an order; approval only allows
// Phase 7 step 7a (reminders).
export default async function SignalsPage({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/signals");
  if (no) return no;
  const r = await attempt(() => db.signalBoard());
  if (!r.ok) return <Failed error={r.error} retry="/admin/signals" />;
  const rows = r.data ?? [];
  return (
    <main>
      <h1>Trade signals <span className="zh" lang="zh-CN">买卖信号</span></h1>
      <AdminNav current="/admin/signals" />
      <p className="banner warn" data-testid="signals-note">
        Signals and paper trading inside the research system: no orders are ever sent. Paper trading is off by default and turned on by a person; an approved signal can only be used for Phase 7 "alerts" (7a). Real orders live in the separate trading service and are off by default.
      </p>
      {rows.length === 0 ? (
        <Empty>No signal definitions yet (sr signals define-example).</Empty>
      ) : (
        rows.map(({ definition: d, backtest: b, backtestDaily, paperDaily, positions, recent }) => {
          const m = (b?.metrics ?? {}) as Record<string, unknown>;
          const rules = d.rules as { entry: Record<string, unknown>; direction: Record<string, unknown>; sizing: Record<string, unknown>; exit: Record<string, unknown> };
          const dev = paperDaily.length ? (paperDaily[paperDaily.length - 1].deviation as { ok?: boolean; band?: number[]; paper_mean_daily?: number } | null) : null;
          const need = (m.gate as { paper_sessions_min?: number } | undefined)?.paper_sessions_min ?? 63;
          return (
            <section key={d.signal_definition_id} data-testid={`sigdef-${d.name}`}>
              <h2>
                {d.name} v{d.version}{" "}
                <span className={`badge ${d.status === "approved" ? "ok" : d.status === "rejected" ? "bad" : ""}`} data-testid="sigdef-status">
                  {label(SIGNAL_STATUS_LABEL, d.status)}
                </span>
              </h2>
              <p className="muted">
                Targets {d.input_targets.join(", ")} · pinned models {d.input_model_version_ids.join(", ") || "—"} · cost model {d.cost_model_version} · gate {d.gate_config_version} · {etDateTime(d.created_at)}
                {d.supersedes_definition_id && ` · supersedes ${d.supersedes_definition_id}`}
              </p>
              <dl className="kv" data-testid="sigdef-rules">
                <dt>Entry</dt>
                <dd>
                  {String(rules.entry.target)} probability ≥ {pct(rules.entry.min_prob)}, edge ≥ {pct(rules.entry.min_edge)}
                </dd>
                <dt>Direction</dt>
                <dd>
                  {(rules.direction.sides as string[]).join(" / ")}, {rules.direction.hedge === "basket" ? "with an offsetting peer basket position (relative position)" : "no hedge"}
                </dd>
                <dt>Sizing</dt>
                <dd>Per trade ≤ {String(rules.sizing.max_weight_pct)}% of account, scaled inversely by σ̂</dd>
                <dt>Stop / take profit / hold</dt>
                <dd>
                  −{String(rules.exit.stop_sigma)}σ / +{String(rules.exit.take_sigma)}σ / max {String(rules.exit.max_hold_sessions)} trading days
                </dd>
              </dl>
              <h3>Backtest (out of sample, walk-forward, after costs)</h3>
              {!b ? (
                <Empty>No backtest yet.</Empty>
              ) : (
                <>
                  <p data-testid="backtest-gate">
                    <span className={`badge ${b.gate_result === "pass" ? "ok" : "bad"}`}>{b.gate_result === "pass" ? "Pass" : "Fail"}</span> {b.backtest_run_id} · out of sample{" "}
                    {String(m.oos_sessions)} trading days · {String(m.n_trades)} trades · hit rate {pct(m.hit_rate)} · mean daily net excess {num(Number(m.mean_daily_return) * 1e4, 2)}bp (95% CI{" "}
                    {ci((m.mean_daily_return_ci95 as number[] | undefined)?.map((v) => v * 1e4), 2)}bp) · max drawdown {num(m.max_drawdown_pct, 2)}% · mean cost {num(m.mean_cost_pp, 2)}pp / trade
                  </p>
                  {b.failed_conditions.length > 0 && (
                    <ul data-testid="backtest-failed">
                      {b.failed_conditions.map((c) => (
                        <li key={c}>{condText(c)}</li>
                      ))}
                    </ul>
                  )}
                  <EquityChart title="Backtest equity (latest out-of-sample period)" rows={backtestDaily} testId="equity-backtest" />
                </>
              )}
              <h3>Paper trading</h3>
              <p data-testid="paper-clock">
                Running {paperDaily.length} / {need} trading days
                {dev && (
                  <span className={`badge ${dev.ok ? "ok" : "bad"}`} data-testid="paper-deviation">
                    {" "}
                    {dev.ok ? "No significant deviation from backtest" : "Deviates from backtest"}
                  </span>
                )}
              </p>
              <EquityChart title="Paper trading equity" rows={paperDaily} testId="equity-paper" />
              <h3>Positions</h3>
              <div className="table-wrap">
                <table data-testid="positions">
                  <thead>
                    <tr>
                      <th>Security</th>
                      <th>Direction</th>
                      <th>Weight</th>
                      <th>Entry</th>
                      <th>Status</th>
                      <th>Exit</th>
                      <th>Net relative return</th>
                    </tr>
                  </thead>
                  <tbody>
                    {positions.map((p) => (
                      <tr key={p.paper_position_id}>
                        <td>{p.security_id}</td>
                        <td>{p.direction === "long" ? "Long" : "Short"} (vs basket)</td>
                        <td>{Number(p.weight).toFixed(2)}%</td>
                        <td>{p.entry_session}</td>
                        <td>{p.status === "open" ? "Open" : "Closed"}</td>
                        <td>{p.exit_session ? `${p.exit_session} · ${p.exit_reason}` : "—"}</td>
                        <td>{p.net_ret_pp == null ? "—" : `${Number(p.net_ret_pp).toFixed(2)}pp`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>Recent signals</h3>
              <ul data-testid="recent-signals">
                {recent.map((s) => (
                  <li key={s.signal_id} data-testid={`signal-${s.security_id}`}>
                    {s.session_date} · {s.security_id} · {s.action === "enter" ? `Enter ${s.direction === "long" ? "long" : "short"} ${Number(s.size_pct).toFixed(2)}%` : "No entry"}
                    {s.action !== "enter" && ((s.reasons as { blocked?: string[] }).blocked?.length ? ` (${(s.reasons as { blocked: string[] }).blocked.join(", ")})` : " (edge too small)")} ·
                    forecasts {s.prediction_ids.join(", ")}
                  </li>
                ))}
              </ul>
            </section>
          );
        })
      )}
    </main>
  );
}
