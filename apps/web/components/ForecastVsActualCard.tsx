import type { ForecastAccuracyRollups, ForecastVsActual } from "contracts";

import { FvaChart } from "@/components/FvaChart";
import { CLASS_LABEL, etTime, label, TARGET_LABEL } from "@/lib/format";
import type { FvaView } from "@/lib/data/types";

// Stock page "Forecast vs actual" card (DP 2.25; D-44; AC-54): the latest settled slot forecast of the session with its two
// curves and settlement, the current (unsettled) slot forecast, and the accuracy rollups. Metrics are null below
// the minimum settled count, which shows as "Not enough samples" with the counts (fva-0.1).
const SLOT_TIME: Record<string, string> = { s0830_pre_open: "08:30", s1000: "10:00", s1130: "11:30", s1300: "13:00", s1430: "14:30", s1630_next: "16:30" };
const WINDOW_LABEL: Record<string, string> = { session: "Today", rolling_20d: "Last 20 trading days", rolling_60d: "Last 60 trading days", since_live: "Since going live" };

type Path = { method: string; unit: string | null; points: { min: number; p10?: number; p50?: number; p90?: number }[] };
const pp = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${Number(v).toFixed(2)}pp`);
const pct = (v: number | null | undefined) => (v == null ? "—" : `${(Number(v) * 100).toFixed(0)}%`);

function slotName(r: ForecastVsActual): string {
  return `${SLOT_TIME[r.schedule_slot_id ?? ""] ?? r.schedule_slot_id ?? "Off-schedule"} ${label(TARGET_LABEL, r.target_id)}`;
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
  if (rs.length === 0) return <p className="muted">No accuracy statistics yet.</p>;
  return (
    <div className="table-wrap">
      <table data-testid="fva-accuracy">
        <thead>
          <tr>
            <th>Window</th>
            <th>Published / settled</th>
            <th>Hit rate</th>
            <th>Brier</th>
            <th>p80 coverage</th>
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
                  Not enough samples ({r.n_settled} settled; metrics need at least 30)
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
        <p className="muted">No scheduled forecasts yet today.</p>
      ) : (
        <>
          {settled && (
            <div data-testid="fva-settled">
              <h3>
                {slotName(settled)} <small className="muted">Settled · window {etTime(settled.t0_at ?? null)} → {etTime(settled.target_end_at ?? null)}</small>
              </h3>
              <Chart r={settled} />
              <p data-testid="fva-outcome">
                Outcome: <b>{label(CLASS_LABEL, settled.outcome_class ?? "—")}</b> (actual relative {pp((settled.actual_path as unknown as { relative_pp: number }[]).at(-1)?.relative_pp)}) ·{" "}
                {settled.hit ? "Hit" : "Miss"} · Brier {settled.brier == null ? "—" : Number(settled.brier).toFixed(3)} · Inside p10–p90 range:{" "}
                {settled.inside_p80 == null ? "—" : settled.inside_p80 ? "Yes" : "No"} · Residual {pp(settled.residual_pp)}
              </p>
            </div>
          )}
          {current && (
            <div data-testid="fva-current">
              <h3>
                {slotName(current)} <small className="muted">In progress · settles at {etTime(current.target_end_at ?? null)}</small>
              </h3>
              <Chart r={current} />
            </div>
          )}
        </>
      )}
      <h3>Accuracy (60-min direction, primary-score samples)</h3>
      <Accuracy rollups={view.rollups} />
      <p className="muted" style={{ fontSize: "0.8rem" }}>
        The forecast curve shows the locked quantiles scaled by √(t/T) (sqrt_time_v1); it is not a multi-horizon model. The actual curve uses only synchronized eligible quotes received at the time.
      </p>
    </section>
  );
}
