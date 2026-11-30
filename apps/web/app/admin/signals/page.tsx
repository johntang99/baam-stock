import { AdminNav } from "@/components/AdminNav";
import { EquityChart } from "@/components/EquityChart";
import { attempt, Empty, Failed } from "@/components/States";
import { ci, denied, num, pct } from "@/lib/admin-page";
import { SIGNAL_STATUS_LABEL } from "@/lib/data/backoffice-types";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const COND: Record<string, string> = {
  excess_return_ci_lower_not_above_0: "扣成本后相对同行篮子的超额收益，95% 区间下界不大于 0",
  turnover_too_high: "换手率过高",
  capacity_exceeded: "容量不足（仓位超过日均成交额上限）",
};
const condText = (c: string) =>
  COND[c] ??
  (c.startsWith("oos_sessions_lt_") ? `样本外交易日少于 ${c.split("_").pop()}` : c.startsWith("max_drawdown_gt_") ? "最大回撤超过上限" : c.startsWith("trades_lt_") ? "交易笔数不足" : c);

// 研发后台 · 买卖信号 (DP 6.09; roadmap-0.3 §2): versioned definitions, the latest walk-forward backtest with costs and its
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
      <h1>买卖信号</h1>
      <AdminNav current="/admin/signals" />
      <p className="banner warn" data-testid="signals-note">
        研究系统内的信号与模拟盘：不发送任何订单。模拟盘默认关闭，由人打开；信号批准后只可用于第 7 阶段的"提醒"（7a），真实下单在独立的交易服务中，默认关闭。
      </p>
      {rows.length === 0 ? (
        <Empty>还没有信号定义（sr signals define-example）。</Empty>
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
                目标 {d.input_targets.join("、")} · 固定模型 {d.input_model_version_ids.join("、") || "—"} · 成本模型 {d.cost_model_version} · 门槛 {d.gate_config_version} · {etDateTime(d.created_at)}
                {d.supersedes_definition_id && ` · 取代 ${d.supersedes_definition_id}`}
              </p>
              <dl className="kv" data-testid="sigdef-rules">
                <dt>入场</dt>
                <dd>
                  {String(rules.entry.target)} 概率 ≥ {pct(rules.entry.min_prob)}，优势 ≥ {pct(rules.entry.min_edge)}
                </dd>
                <dt>方向</dt>
                <dd>
                  {(rules.direction.sides as string[]).join(" / ")}，{rules.direction.hedge === "basket" ? "同时反向持有同行篮子（相对头寸）" : "不对冲"}
                </dd>
                <dt>仓位</dt>
                <dd>单笔 ≤ {String(rules.sizing.max_weight_pct)}% 账户，按 σ̂ 反向缩放</dd>
                <dt>止损 / 止盈 / 持有</dt>
                <dd>
                  −{String(rules.exit.stop_sigma)}σ / +{String(rules.exit.take_sigma)}σ / 最长 {String(rules.exit.max_hold_sessions)} 个交易日
                </dd>
              </dl>
              <h3>回测（样本外，按时间滚动前推，含成本）</h3>
              {!b ? (
                <Empty>还没有回测。</Empty>
              ) : (
                <>
                  <p data-testid="backtest-gate">
                    <span className={`badge ${b.gate_result === "pass" ? "ok" : "bad"}`}>{b.gate_result === "pass" ? "达标" : "未达标"}</span> {b.backtest_run_id} · 样本外{" "}
                    {String(m.oos_sessions)} 个交易日 · {String(m.n_trades)} 笔 · 命中 {pct(m.hit_rate)} · 日均净超额 {num(Number(m.mean_daily_return) * 1e4, 2)}bp（95% 区间{" "}
                    {ci((m.mean_daily_return_ci95 as number[] | undefined)?.map((v) => v * 1e4), 2)}bp）· 最大回撤 {num(m.max_drawdown_pct, 2)}% · 平均成本 {num(m.mean_cost_pp, 2)}pp / 笔
                  </p>
                  {b.failed_conditions.length > 0 && (
                    <ul data-testid="backtest-failed">
                      {b.failed_conditions.map((c) => (
                        <li key={c}>{condText(c)}</li>
                      ))}
                    </ul>
                  )}
                  <EquityChart title="回测净值（最近样本外区间）" rows={backtestDaily} testId="equity-backtest" />
                </>
              )}
              <h3>模拟盘</h3>
              <p data-testid="paper-clock">
                已运行 {paperDaily.length} / {need} 个交易日
                {dev && (
                  <span className={`badge ${dev.ok ? "ok" : "bad"}`} data-testid="paper-deviation">
                    {" "}
                    {dev.ok ? "与回测无显著偏离" : "与回测偏离"}
                  </span>
                )}
              </p>
              <EquityChart title="模拟盘净值" rows={paperDaily} testId="equity-paper" />
              <h3>持仓</h3>
              <div className="table-wrap">
                <table data-testid="positions">
                  <thead>
                    <tr>
                      <th>证券</th>
                      <th>方向</th>
                      <th>权重</th>
                      <th>入场</th>
                      <th>状态</th>
                      <th>退出</th>
                      <th>净相对收益</th>
                    </tr>
                  </thead>
                  <tbody>
                    {positions.map((p) => (
                      <tr key={p.paper_position_id}>
                        <td>{p.security_id}</td>
                        <td>{p.direction === "long" ? "做多" : "做空"}（相对篮子）</td>
                        <td>{Number(p.weight).toFixed(2)}%</td>
                        <td>{p.entry_session}</td>
                        <td>{p.status === "open" ? "持有中" : "已平仓"}</td>
                        <td>{p.exit_session ? `${p.exit_session} · ${p.exit_reason}` : "—"}</td>
                        <td>{p.net_ret_pp == null ? "—" : `${Number(p.net_ret_pp).toFixed(2)}pp`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>最近信号</h3>
              <ul data-testid="recent-signals">
                {recent.map((s) => (
                  <li key={s.signal_id} data-testid={`signal-${s.security_id}`}>
                    {s.session_date} · {s.security_id} · {s.action === "enter" ? `入场 ${s.direction === "long" ? "做多" : "做空"} ${Number(s.size_pct).toFixed(2)}%` : "不入场"}
                    {s.action !== "enter" && ((s.reasons as { blocked?: string[] }).blocked?.length ? `（${(s.reasons as { blocked: string[] }).blocked.join("、")}）` : "（优势不足）")} ·
                    预测 {s.prediction_ids.join("、")}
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
