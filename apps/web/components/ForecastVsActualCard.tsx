import type { ForecastAccuracyRollups, ForecastVsActual } from "contracts";

import Link from "next/link";

import { FvaChart } from "@/components/FvaChart";
import { SessionFvaChart } from "@/components/SessionFvaChart";
import { CLASS_LABEL, etTime, label, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import type { FvaView } from "@/lib/data/types";
import { lastA, lastQ, LookaheadError, SCHEDULE_VERSION, sessionFva, type SessionFva, type SlotLine, slotMarks, type Window } from "@/lib/session-fva";

// Stock page "Forecast vs actual" card (DP 2.25; D-43, D-44; AC-54; prototype "预测与实际"): the whole session — every
// slot window on one clock and a row per scheduled slot — then the latest settled slot forecast with its two curves and
// settlement, the current (unsettled) one, and the accuracy rollups. Metrics are null below
// the minimum settled count, which shows as "Not enough samples" with the counts (fva-0.1).
const SLOT_TIME: Record<string, string> = { s0830_pre_open: "08:30", s1000: "10:00", s1130: "11:30", s1300: "13:00", s1430: "14:30", s1630_next: "16:30" };
const SLOT_KIND: Record<string, string> = { pre_open_outlook: "pre-open outlook", post_close_outlook: "post-close outlook for the next session" };
const STATUS_CLS: Record<string, string> = { settled: "ok", published: "", awaiting_settlement: "warn", abstained: "warn", unsettleable: "bad" };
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
  const r20 = rs.find((r) => r.window === "rolling_20d");
  return (
    <div className="table-wrap">
      <table data-testid="fva-accuracy">
        <thead>
          <tr>
            <th>Window</th>
            <th>Published / settled</th>
            <th>Hit rate</th>
            <th>Brier</th>
            <th>BSS vs base rate</th>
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
                <td colSpan={4} className="muted">
                  Not enough samples ({r.n_settled} settled; metrics need at least 30)
                </td>
              ) : (
                <>
                  <td>{pct(r.hit_rate)}</td>
                  <td>{r.brier == null ? "—" : Number(r.brier).toFixed(3)}</td>
                  <td>{r.bss_class_frequency == null ? "—" : `${r.bss_class_frequency > 0 ? "+" : ""}${Number(r.bss_class_frequency).toFixed(3)}`}</td>
                  <td>{pct(r.coverage_p80)}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {r20 && (
        <p className="small muted" data-testid="fva-denominators">
          Denominators, last 20 trading days: {r20.n_published} published, {r20.n_settled} settled, {r20.n_abstained} abstained, {r20.n_unsettleable} could not be settled.
          These comparisons feed the weekly training review (<Link href="/admin/fva">back office · forecast vs actual</Link>); single results never retune a model.
        </p>
      )}
    </div>
  );
}

const winLabel = (w: Window) => `${SLOT_TIME[w.slot_id ?? ""] ?? "Off-schedule"} ${label(TARGET_LABEL, w.target_id)}`;

/** p50 [p10, p90] of the locked forecast's final point (relative pp, or move size for regular_60m_move). */
function Forecast({ r }: { r: ForecastVsActual }) {
  const q = lastQ(r);
  if (!q) return <span className="muted">—</span>;
  const move = (r.forecast_path as unknown as Path).unit === "abs_relative_pp";
  return (
    <>
      {move ? "move " : ""}p50 <b>{pp(q.p50)}</b>{" "}
      <span className="muted small">
        [{pp(q.p10)}, {pp(q.p90)}]
      </span>
    </>
  );
}

function Actual({ r }: { r: ForecastVsActual }) {
  const a = lastA(r);
  if (r.status === "settled") return <>{a ? pp(a.relative_pp) : "—"}{r.outcome_class ? ` → ${label(CLASS_LABEL, r.outcome_class)}` : ""}</>;
  if (a && a.min > 0) return <span className="muted">so far {pp(a.relative_pp)} (+{a.min} min)</span>;
  return <span className="muted">—</span>;
}

function SlotRows({ line, live }: { line: SlotLine; live: boolean }) {
  const { slot, rows, note } = line;
  const name = (
    <>
      {slot.time_et}
      {SLOT_KIND[slot.kind] ? <div className="small muted">{SLOT_KIND[slot.kind]}</div> : null}
    </>
  );
  if (rows.length === 0) {
    return (
      <tr className={note === "pending" ? "pending" : ""} data-testid={`slot-row-${slot.slot_id}`}>
        <td>{name}</td>
        <td className="small">{slot.target_ids.map((t) => label(TARGET_LABEL, t)).join(", ")}</td>
        <td colSpan={6} className="muted small">
          {note === "pending" ? `Not yet (publishes at ${slot.time_et} ET)` : live ? "No forecast recorded (missed, abstained or not scheduled)" : "No forecast recorded for this slot"}
        </td>
      </tr>
    );
  }
  return (
    <>
      {rows.map((r, i) => (
        <tr key={r.prediction_id} data-testid={`slot-row-${slot.slot_id}${i ? `-${r.target_id}` : ""}`}>
          {i === 0 ? <td rowSpan={rows.length}>{name}</td> : null}
          <td className="small">{label(TARGET_LABEL, r.target_id)}</td>
          <td>
            <span className={`badge ${STATUS_CLS[r.status] ?? ""}`}>{label(STATUS_LABEL, r.status)}</span>
          </td>
          <td className="tnum">
            <Forecast r={r} />
          </td>
          <td className="tnum">
            <Actual r={r} />
          </td>
          <td>
            {r.status === "settled" ? (
              <span className="row">
                {r.hit != null && <span className={`badge ${r.hit ? "ok" : "bad"}`}>{r.hit ? "✓ Hit" : "✗ Miss"}</span>}
                {r.inside_p80 != null && <span className={`badge ${r.inside_p80 ? "" : "bad"}`}>{r.inside_p80 ? "Inside p10–p90" : "Outside p10–p90"}</span>}
              </span>
            ) : (
              "—"
            )}
          </td>
          <td className="tnum">{r.brier == null ? "—" : Number(r.brier).toFixed(3)}</td>
          <td className="small">
            <Link href={`/predictions/${r.prediction_id}`}>Forecast</Link>
            {r.status === "settled" ? (
              <>
                {" · "}
                <Link href={`/replay/${r.prediction_id}?step=1`}>Replay</Link>
              </>
            ) : null}
          </td>
        </tr>
      ))}
    </>
  );
}

function Session({ v }: { v: SessionFva }) {
  return (
    <div data-testid="fva-session">
      <h3>
        Session {v.session_date}{" "}
        <small className="muted">
          {v.live ? "today" : "latest session with forecasts"} · schedule {SCHEDULE_VERSION} · ET
        </small>
      </h3>
      <p className="small muted">
        At each slot (10:00, 11:30, 13:00, 14:30) the previous window settles and a new forecast is published. Each window is drawn from its start quote: the solid
        line is the actual return relative to the peer basket, the dashed line and shading the forecast locked at publication (the path in between is scaled by √time
        for illustration; only the end point is model output).
      </p>
      {v.windows.length > 0 ? (
        <SessionFvaChart windows={v.windows} marks={slotMarks()} nowMin={v.now_min} title="Session forecast vs actual"
          labels={Object.fromEntries(v.windows.map((w) => [w.prediction_id, winLabel(w)]))}
        />
      ) : (
        <p className="muted">No intraday relative-return windows in this session.</p>
      )}
      <div className="table-wrap">
        <table className="fva-slots" data-testid="fva-slots">
          <thead>
            <tr>
              <th>Slot</th>
              <th>Target</th>
              <th>Status</th>
              <th>Forecast (relative)</th>
              <th>Actual</th>
              <th>Result</th>
              <th>Brier</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {v.slots.map((l) => (
              <SlotRows key={l.slot.slot_id} line={l} live={v.live} />
            ))}
          </tbody>
        </table>
      </div>
      {v.off_schedule.length > 0 && (
        <p className="small muted" data-testid="fva-off-schedule">
          Also this session, outside the schedule (event or user-supplement runs, scored separately):{" "}
          {v.off_schedule.map((r, i) => (
            <span key={r.prediction_id}>
              {i ? ", " : ""}
              <Link href={`/predictions/${r.prediction_id}`}>
                {etTime(r.t0_at ?? null)} {label(TARGET_LABEL, r.target_id)}
              </Link>
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

export function ForecastVsActualCard({ view, now }: { view: FvaView; now: string }) {
  const slots = view.rows.filter((r) => r.target_id === "regular_60m" && r.schedule_slot_id);
  const settled = slots.filter((r) => r.status === "settled").sort((a, b) => (a.t0_at ?? "").localeCompare(b.t0_at ?? "")).at(-1);
  const current = slots.filter((r) => r.status === "published").sort((a, b) => (a.t0_at ?? "").localeCompare(b.t0_at ?? "")).at(-1);
  let session: SessionFva | null = null;
  let ahead: string | null = null;
  if (view.rows.length) {
    try {
      session = sessionFva(view.rows, now);
    } catch (e) {
      if (!(e instanceof LookaheadError)) throw e;
      ahead = e.message;
    }
  }
  return (
    <section className="card" data-testid="fva-card">
      {ahead && (
        <p className="notice warn" data-testid="fva-lookahead">
          Forecast data is later than the page clock ({ahead}); the session view is withheld.
        </p>
      )}
      {session && <Session v={session} />}
      {slots.length === 0 ? (
        <p className="muted">No scheduled forecasts yet today.</p>
      ) : (
        <div className="cards g2 fva-latest">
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
        </div>
      )}
      <h3>Accuracy (60-min direction, primary-score samples)</h3>
      <Accuracy rollups={view.rollups} />
      <p className="muted" style={{ fontSize: "0.8rem" }}>
        The forecast curve shows the locked quantiles scaled by √(t/T) (sqrt_time_v1); it is not a multi-horizon model. The actual curve uses only synchronized eligible quotes received at the time.
      </p>
    </section>
  );
}
