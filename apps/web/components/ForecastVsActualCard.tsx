import type { ForecastAccuracyRollups, ForecastVsActual } from "contracts";

import { FvaChart } from "@/components/FvaChart";
import { CLASS_LABEL, etTime, label, TARGET_LABEL } from "@/lib/format";
import type { FvaView } from "@/lib/data/types";

// Stock page "预测与实际" card (DP 2.25; D-44; AC-54): the latest settled slot forecast of the session with its two
// curves and settlement, the current (unsettled) slot forecast, and the accuracy rollups. Metrics are null below
// the minimum settled count, which shows as "样本不足" with the counts (fva-0.1).
const SLOT_TIME: Record<string, string> = { s0830_pre_open: "08:30", s1000: "10:00", s1130: "11:30", s1300: "13:00", s1430: "14:30", s1630_next: "16:30" };
const WINDOW_LABEL: Record<string, string> = { session: "当日", rolling_20d: "近 20 个交易日", rolling_60d: "近 60 个交易日", since_live: "上线以来" };

type Path = { method: string; unit: string | null; points: { min: number; p10?: number; p50?: number; p90?: number }[] };
const pp = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${Number(v).toFixed(2)}pp`);
const pct = (v: number | null | undefined) => (v == null ? "—" : `${(Number(v) * 100).toFixed(0)}%`);

function slotName(r: ForecastVsActual): string {
  return `${SLOT_TIME[r.schedule_slot_id ?? ""] ?? r.schedule_slot_id ?? "非时刻表"} ${label(TARGET_LABEL, r.target_id)}`;
}

function Chart({ r }: { r: ForecastVsActual }) {
  const fp = r.forecast_path as unknown as Path;
  const actual = (r.actual_path ?? []) as unknown as { min: number; relative_pp: number }[];
  const minutes = fp.points.at(-1)?.min ?? 60;
  return <FvaChart forecast={fp.points} actual={actual} minutes={minutes} title={slotName(r)} />;
}

function Accuracy({ rollups }: { rollups: ForecastAccuracyRollups[] }) {
  const order = ["session", "rolling_20d", "rolling_60d", "since_live"];
  const rs = rollups.filter((r) => r.target_id === "regular_60m").sort((a, b) => order.indexOf(a.window) - order.indexOf(b.window));
  if (rs.length === 0) return <p className="muted">还没有准确率统计。</p>;
  return (
    <div className="table-wrap">
      <table data-testid="fva-accuracy">
        <thead>
          <tr>
            <th>窗口</th>
            <th>已发布 / 已结算</th>
            <th>命中率</th>
            <th>Brier</th>
            <th>p80 覆盖</th>
          </tr>
        </thead>
        <tbody>
          {rs.map((r) => (
            <tr key={r.window} data-testid={`acc-${r.window}`}>
              <td>{WINDOW_LABEL[r.window] ?? r.window}</td>
              <td>
                {r.n_published} / {r.n_settled}
              </td>
              {r.hit_rate == null ? (
                <td colSpan={3} className="muted">
                  样本不足（已结算 {r.n_settled} 条，少于 30 条不计算指标）
                </td>
              ) : (
                <>
                  <td>{pct(r.hit_rate)}</td>
                  <td>{r.brier == null ? "—" : Number(r.brier).toFixed(3)}</td>
                  <td>{pct(r.coverage_p80)}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ForecastVsActualCard({ view }: { view: FvaView }) {
  const slots = view.rows.filter((r) => r.target_id === "regular_60m" && r.schedule_slot_id);
  const settled = slots.filter((r) => r.status === "settled").sort((a, b) => (a.t0_at ?? "").localeCompare(b.t0_at ?? "")).at(-1);
  const current = slots.filter((r) => r.status === "published").sort((a, b) => (a.t0_at ?? "").localeCompare(b.t0_at ?? "")).at(-1);
  return (
    <section className="card" data-testid="fva-card">
      {slots.length === 0 ? (
        <p className="muted">今天还没有时刻表预测。</p>
      ) : (
        <>
          {settled && (
            <div data-testid="fva-settled">
              <h3>
                {slotName(settled)} <small className="muted">已结算 · 窗口 {etTime(settled.t0_at ?? null)} → {etTime(settled.target_end_at ?? null)}</small>
              </h3>
              <Chart r={settled} />
              <p data-testid="fva-outcome">
                结果：<b>{label(CLASS_LABEL, settled.outcome_class ?? "—")}</b>（实际相对 {pp((settled.actual_path as unknown as { relative_pp: number }[]).at(-1)?.relative_pp)}）·{" "}
                {settled.hit ? "命中" : "未命中"} · Brier {settled.brier == null ? "—" : Number(settled.brier).toFixed(3)} · 落在 p10–p90 区间：
                {settled.inside_p80 == null ? "—" : settled.inside_p80 ? "是" : "否"} · 残差 {pp(settled.residual_pp)}
              </p>
            </div>
          )}
          {current && (
            <div data-testid="fva-current">
              <h3>
                {slotName(current)} <small className="muted">进行中 · 结算于 {etTime(current.target_end_at ?? null)}</small>
              </h3>
              <Chart r={current} />
            </div>
          )}
        </>
      )}
      <h3>准确率（60 分钟方向，主评分样本）</h3>
      <Accuracy rollups={view.rollups} />
      <p className="muted" style={{ fontSize: "0.8rem" }}>
        预测曲线为锁定分位数按 √(t/T) 缩放的展示（sqrt_time_v1），不是多时段模型；实际曲线只用当时已收到的同步合格报价。
      </p>
    </section>
  );
}
