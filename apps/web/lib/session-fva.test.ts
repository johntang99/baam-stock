// SYNTHETIC rows (虚构): whole-session forecast vs actual layout, the schedule mirror and the lookahead guard.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import type { ForecastVsActual } from "contracts";

import { etClock, LookaheadError, sessionFva, slotMarks, SLOTS } from "./session-fva.ts";

const row = (over: Partial<ForecastVsActual>): ForecastVsActual =>
  ({
    schema_version: "contract-1.6",
    prediction_id: "pred_x",
    security_id: "sec_nvda",
    session_date: "2026-12-01",
    target_id: "regular_60m",
    schedule_slot_id: "s1000",
    t0_at: "2026-12-01T15:00:02.000Z", // 10:00 ET
    target_end_at: "2026-12-01T16:00:02.000Z",
    forecast_path: { method: "sqrt_time_v1", unit: "relative_pp", points: [{ min: 0, p10: 0, p50: 0, p90: 0 }, { min: 60, p10: -0.5, p50: 0.1, p90: 0.8 }] },
    actual_path: [{ min: 0, relative_pp: 0 }, { min: 60, relative_pp: 0.42 }],
    status: "settled",
    outcome_class: "outperform",
    hit: true,
    brier: 0.38,
    inside_p80: true,
    inside_p90: null,
    residual_pp: 0.32,
    abs_move_error_pp: null,
    ...over,
  }) as ForecastVsActual;

test("schedule mirror matches config/forecast_schedule.yaml", () => {
  const yaml = readFileSync(new URL("../../../config/forecast_schedule.yaml", import.meta.url), "utf8");
  assert.match(yaml, /schedule_version: sched-0\.1/);
  const lines = [...yaml.matchAll(/slot_id: (\w+),\s+time_et: "([\d:]+)", kind: (\w+),\s+target_ids: \[([^\]]+)\]/g)];
  assert.deepEqual(
    lines.map((m) => ({ slot_id: m[1], time_et: m[2], kind: m[3], target_ids: m[4].split(",").map((s) => s.trim()) })),
    SLOTS.map((s) => ({ ...s, target_ids: [...s.target_ids] })),
  );
});

test("etClock gives the ET date and minute (EST and EDT)", () => {
  assert.deepEqual(etClock("2026-12-01T15:00:02.000Z"), { date: "2026-12-01", minute: 600 });
  assert.deepEqual(etClock("2026-07-01T14:00:00.000Z"), { date: "2026-07-01", minute: 600 });
  assert.deepEqual(etClock("2026-12-02T02:30:00.000Z"), { date: "2026-12-01", minute: 21 * 60 + 30 });
});

test("live session: slots before the clock without rows are 'none', later ones 'pending'", () => {
  const v = sessionFva(
    [row({}), row({ prediction_id: "p2", schedule_slot_id: "s1130", t0_at: "2026-12-01T16:30:01.000Z", status: "published", actual_path: [], inside_p80: null })],
    "2026-12-01T16:31:00.000Z", // 11:31 ET
  );
  assert.equal(v.live, true);
  assert.equal(v.now_min, 121);
  assert.deepEqual(
    v.slots.map((s) => [s.slot.slot_id, s.rows.length, s.note]),
    [["s0830_pre_open", 0, "none"], ["s1000", 1, null], ["s1130", 1, null], ["s1300", 0, "pending"], ["s1430", 0, "pending"], ["s1630_next", 0, "pending"]],
  );
  assert.deepEqual(v.windows.map((w) => [w.start, w.settled_pp]), [[30, 0.42], [120, null]]);
});

test("past session: no pending slots and no clock line", () => {
  const v = sessionFva([row({})], "2026-12-03T15:00:00.000Z");
  assert.equal(v.live, false);
  assert.equal(v.now_min, null);
  assert.ok(v.slots.every((s) => s.note !== "pending"));
});

test("move-size rows go in the table, not on the relative-return chart; off-schedule rows are kept apart", () => {
  const move = row({ prediction_id: "pm", target_id: "regular_60m_move", forecast_path: { method: "sqrt_time_v1", unit: "abs_relative_pp", points: [] } as never });
  const ev = row({ prediction_id: "pe", schedule_slot_id: null, t0_at: "2026-12-01T15:20:02.000Z" });
  const v = sessionFva([row({}), move, ev], "2026-12-03T15:00:00.000Z");
  assert.deepEqual(v.slots[1].rows.map((r) => r.target_id), ["regular_60m", "regular_60m_move"]);
  assert.deepEqual(v.windows.map((w) => w.prediction_id), ["pred_x", "pe"]);
  assert.deepEqual(v.off_schedule.map((r) => r.prediction_id), ["pe"]);
});

test("a window starting after the clock is lookahead", () => {
  assert.throws(() => sessionFva([row({})], "2026-12-01T14:59:00.000Z"), LookaheadError);
});

test("slot markers are the intraday slots on the 09:30 axis", () => {
  assert.deepEqual(slotMarks().map((m) => m.at), [30, 120, 210, 300]);
});
