// SYNTHETIC rows (虚构): the expected-move card picks the newest move model per target and scores coverage.
import assert from "node:assert/strict";
import { test } from "node:test";

import { bounds, isInside, type MoveRangeRow, moveTargets, nominal } from "./moverange.ts";

const row = (id: string, t: string, m: string, pub: string, actual: number | null): MoveRangeRow => ({
  prediction_id: id,
  target_row_id: t,
  model_version_id: m,
  published_at: pub,
  target_end_at: null,
  quantiles: { p10: -2, p50: 0.1, p90: 2.5 },
  reference: { p10: -2.4, p50: 0, p90: 2.4 },
  actual_pp: actual,
});

test("bounds and nominal coverage from the quantile keys", () => {
  assert.deepEqual(bounds({ p90: 3, p10: -1, p50: 0.5 }), { lo: -1, mid: 0.5, hi: 3 });
  assert.equal(nominal({ p10: -1, p50: 0, p90: 1 }), 0.8);
  assert.equal(bounds({ p50: 1 }), null);
  assert.equal(isInside(row("a", "t", "m", "2026-12-01T21:30:00Z", 2.5)), true);
  assert.equal(isInside(row("a", "t", "m", "2026-12-01T21:30:00Z", -2.01)), false);
  assert.equal(isInside(row("a", "t", "m", "2026-12-01T21:30:00Z", null)), null);
});

test("newest model per target, latest forecast first, coverage over settled rows only", () => {
  const T = "tgt_close_5d_v1";
  const rows = [
    row("old_model", T, "mdl_01A", "2026-12-04T21:30:00Z", 9),
    row("p1", T, "mdl_01B", "2026-12-01T21:30:00Z", 1.0),
    row("p2", T, "mdl_01B", "2026-12-02T21:30:00Z", 3.0),
    row("p3", T, "mdl_01B", "2026-12-03T21:30:00Z", null),
  ];
  const [x] = moveTargets(rows, ["tgt_close_1d_v1", T], Date.parse("2026-12-05T00:00:00Z"));
  assert.equal(x.model_version_id, "mdl_01B");
  assert.equal(x.latest.prediction_id, "p3");
  assert.deepEqual(x.settled.map((r) => r.prediction_id), ["p2", "p1"]);
  assert.equal(x.inside, 1);
});

test("a forecast published after now is never shown (as_of)", () => {
  const T = "tgt_close_1d_v1";
  const rows = [row("past", T, "mdl_01B", "2026-12-01T21:30:00Z", null), row("future", T, "mdl_01B", "2026-12-08T21:30:00Z", null)];
  const [x] = moveTargets(rows, [T], Date.parse("2026-12-02T00:00:00Z"));
  assert.equal(x.latest.prediction_id, "past");
  assert.deepEqual(moveTargets(rows, [T], Date.parse("2026-11-30T00:00:00Z")), []);
});
