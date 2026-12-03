// Whole-session forecast vs actual (DP 2.25; D-43, D-44; prototype "预测与实际" card): every scheduled slot of the
// session in one table, and the relative-return windows placed on one 09:30–16:00 ET axis. Pure functions; the
// page passes the rows of one session and the clock.
import type { ForecastVsActual } from "contracts";

// Mirror of config/forecast_schedule.yaml (sched-0.1); session-fva.test.ts fails if the two drift apart.
export const SCHEDULE_VERSION = "sched-0.1";
export const SLOTS = [
  { slot_id: "s0830_pre_open", time_et: "08:30", kind: "pre_open_outlook", target_ids: ["next_regular_session"] },
  { slot_id: "s1000", time_et: "10:00", kind: "intraday", target_ids: ["regular_60m", "regular_60m_move"] },
  { slot_id: "s1130", time_et: "11:30", kind: "intraday", target_ids: ["regular_60m", "regular_60m_move"] },
  { slot_id: "s1300", time_et: "13:00", kind: "intraday", target_ids: ["regular_60m", "regular_60m_move"] },
  { slot_id: "s1430", time_et: "14:30", kind: "intraday", target_ids: ["regular_60m", "regular_60m_move", "regular_to_close"] },
  { slot_id: "s1630_next", time_et: "16:30", kind: "post_close_outlook", target_ids: ["next_regular_session"] },
] as const;
export type Slot = (typeof SLOTS)[number];

export const OPEN_MIN = 9 * 60 + 30; // 09:30 ET
export const SESSION_MIN = 390; // 09:30–16:00 ET (half days end earlier; the axis stays full length)

export class LookaheadError extends Error {}

const ET_PARTS = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/** ET calendar date (YYYY-MM-DD) and minute of the day of an instant. */
export function etClock(iso: string): { date: string; minute: number } {
  const p = Object.fromEntries(ET_PARTS.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, minute: Number(p.hour) * 60 + Number(p.minute) };
}

const hm = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));

type Path = { unit?: string | null; points?: { min: number; p10?: number; p50?: number; p90?: number }[] };
type APoint = { min: number; relative_pp: number };

export interface Window {
  prediction_id: string;
  slot_id: string | null;
  target_id: string;
  start: number; // minutes after 09:30 ET of t0
  status: string;
  forecast: { min: number; p10?: number; p50?: number; p90?: number }[];
  actual: APoint[];
  settled_pp: number | null;
  inside_p80: boolean | null;
}

export interface SlotLine {
  slot: Slot;
  rows: ForecastVsActual[]; // that slot's forecasts, one per target
  note: "pending" | "none" | null; // no row: not reached yet (live session) or nothing recorded
}

export interface SessionFva {
  session_date: string | null;
  live: boolean; // the session is today (ET) at `nowIso`
  now_min: number | null; // minutes after 09:30 ET when live
  slots: SlotLine[];
  windows: Window[]; // relative-return windows (unit relative_pp) for the session chart
  off_schedule: ForecastVsActual[]; // rows of the session without a slot (event / user-supplement runs)
}

/** Final point of a locked forecast path and of an actual path. */
export const lastQ = (r: ForecastVsActual) => ((r.forecast_path as unknown as Path).points ?? []).at(-1) ?? null;
export const lastA = (r: ForecastVsActual) => ((r.actual_path ?? []) as unknown as APoint[]).at(-1) ?? null;

/**
 * Lay out one session: rows must all be from the same session and none may start after `nowIso` (a forecast window
 * that begins after the page clock is data from the future — LookaheadError).
 */
export function sessionFva(rows: ForecastVsActual[], nowIso: string): SessionFva {
  const now = Date.parse(nowIso);
  for (const r of rows) {
    if (r.t0_at && Date.parse(r.t0_at) > now) throw new LookaheadError(`${r.prediction_id} starts at ${r.t0_at}, after ${nowIso}`);
  }
  const session_date = rows[0]?.session_date ?? null;
  if (rows.some((r) => r.session_date !== session_date)) throw new Error("rows span more than one session");
  const clock = etClock(nowIso);
  const live = session_date != null && clock.date === session_date;
  const now_min = live ? clock.minute - OPEN_MIN : null;
  const slots: SlotLine[] = SLOTS.map((slot) => {
    const mine = rows.filter((r) => r.schedule_slot_id === slot.slot_id).sort((a, b) => slot.target_ids.indexOf(a.target_id as never) - slot.target_ids.indexOf(b.target_id as never));
    const pending = live && clock.minute < hm(slot.time_et);
    return { slot, rows: mine, note: mine.length ? null : pending ? "pending" : "none" };
  });
  const windows: Window[] = rows
    .filter((r) => r.t0_at && (r.forecast_path as unknown as Path).unit === "relative_pp")
    .map((r) => {
      const a = lastA(r);
      return {
        prediction_id: r.prediction_id,
        slot_id: r.schedule_slot_id ?? null,
        target_id: r.target_id,
        start: etClock(r.t0_at!).minute - OPEN_MIN,
        status: r.status,
        forecast: (r.forecast_path as unknown as Path).points ?? [],
        actual: (r.actual_path ?? []) as unknown as APoint[],
        settled_pp: r.status === "settled" && a ? a.relative_pp : null,
        inside_p80: r.inside_p80 ?? null,
      };
    })
    .filter((w) => w.start >= 0 && w.start <= SESSION_MIN)
    .sort((a, b) => a.start - b.start);
  return { session_date, live, now_min, slots, windows, off_schedule: rows.filter((r) => !r.schedule_slot_id) };
}

/** Slot markers on the session axis (intraday slots only). */
export const slotMarks = () => SLOTS.filter((s) => s.kind === "intraday").map((s) => ({ slot_id: s.slot_id, time_et: s.time_et, at: hm(s.time_et) - OPEN_MIN }));
