// OQ-109 accuracy page logic. SYNTHETIC rows (虚构), not real forecasts.
import assert from "node:assert/strict";
import { test } from "node:test";

import { asOf, byModel, byStock, CHANCE_HIT, insideRange, modelName, recent, score, trend, UNIFORM_BRIER, upcoming, type AccuracyRow } from "./accuracy.ts";

const base: AccuracyRow = {
  prediction_id: "pred_a",
  security_id: "sec_nvda",
  target_row_id: "tgt_close_1d_v1",
  is_primary: true,
  model_version_id: "mdl_SYNTHETICMAIN1",
  published_at: "2026-12-02T21:30:00Z",
  target_end_at: "2026-12-04T21:00:00Z",
  predicted_class: "outperform",
  probabilities: { outperform: 0.4, flat: 0.25, underperform: 0.35 },
  interval_method: null,
  range_lo: null,
  range_hi: null,
  settled_at: "2026-12-04T22:00:00Z",
  stock_pct: -7.8,
  basket_pct: -5.9,
  rel_pp: -1.9,
  actual: "underperform",
  hit: false,
  brier: 0.6,
  invalid_reason: null,
};
const row = (o: Partial<AccuracyRow>): AccuracyRow => ({ ...base, ...o });

test("score counts settled forecasts only and averages Brier", () => {
  const rows = [
    row({ prediction_id: "p1", hit: true, brier: 0.4 }),
    row({ prediction_id: "p2", hit: false, brier: 0.6 }),
    row({ prediction_id: "p3", settled_at: null, actual: null, hit: null, brier: null }),
    row({ prediction_id: "p4", invalid_reason: "data_gap", hit: null, brier: null }),
  ];
  const s = score(rows);
  assert.equal(s.settled, 2);
  assert.equal(s.hits, 1);
  assert.equal(s.hitRate, 0.5);
  assert.ok(Math.abs((s.brier ?? 0) - 0.5) < 1e-12);
  assert.equal(s.pending, 1);
  assert.ok(Math.abs(UNIFORM_BRIER - 0.6667) < 1e-3 && Math.abs(CHANCE_HIT - 0.3333) < 1e-3);
});

test("as-of: a forecast published after now is not shown and a later settlement is not known yet (negative)", () => {
  const rows = [row({ prediction_id: "early" }), row({ prediction_id: "late", published_at: "2026-12-05T21:30:00Z", settled_at: null, actual: null, hit: null, brier: null })];
  const now = Date.parse("2026-12-04T21:30:00Z"); // after the window ended, before the settlement was written
  const seen = asOf(rows, now);
  assert.deepEqual(seen.map((r) => r.prediction_id), ["early"]);
  assert.equal(seen[0].settled_at, null);
  assert.equal(seen[0].hit, null);
  assert.equal(score(seen).settled, 0);
  assert.equal(score(seen).pending, 1);
  assert.equal(score(asOf(rows, Date.parse("2026-12-06T00:00:00Z"))).settled, 1);
});

test("move ranges: inside or outside only for settled move-model rows", () => {
  const mv = { is_primary: false, interval_method: "mv-0.1", range_lo: -4, range_hi: 4 };
  assert.equal(insideRange(row({ ...mv, rel_pp: -1.9 })), true);
  assert.equal(insideRange(row({ ...mv, rel_pp: 5 })), false);
  assert.equal(insideRange(row({ ...mv, settled_at: null })), null);
  assert.equal(insideRange(row({})), null);
  const s = score([row({ ...mv, prediction_id: "a", rel_pp: 1 }), row({ ...mv, prediction_id: "b", rel_pp: 9 })]);
  assert.equal(s.ranged, 2);
  assert.equal(s.coverage, 0.5);
});

test("models, stocks, trend, recent and upcoming", () => {
  const rows = [
    row({ prediction_id: "m1", hit: true, brier: 0.5 }),
    row({ prediction_id: "m2", security_id: "sec_amd", target_end_at: "2026-12-07T21:00:00Z", hit: false, brier: 0.7 }),
    row({ prediction_id: "s1", is_primary: false, model_version_id: "mdl_SYNTHETICSHADW", interval_method: "mv-0.1", range_lo: -3, range_hi: 3 }),
    row({ prediction_id: "w1", target_row_id: "tgt_close_5d_v1", model_version_id: "mdl_SYNTHETICMAIN5", settled_at: null, actual: null, hit: null, brier: null, target_end_at: "2026-12-09T21:00:00Z" }),
  ];
  const ms = byModel(rows);
  assert.deepEqual(ms.map((m) => [m.horizon, m.is_primary]), [["1d", true], ["5d", true], ["1d", false]]);
  assert.equal(ms[0].name, "Main model · …CMAIN1");
  assert.equal(modelName(rows[2]), "Shadow · move model · …CSHADW");
  assert.deepEqual(byStock(rows).map((s) => [s.ticker, s.settled, s.pending]), [["AMD", 1, 0], ["NVDA", 1, 1]]);
  const t = trend(rows);
  assert.equal(t.length, 1);
  assert.deepEqual(t[0].points.map((p) => [p.day, p.n, p.hitRate]), [["2026-12-04", 1, 1], ["2026-12-07", 2, 0.5]]);
  assert.ok(Math.abs(t[0].points[1].brier - 0.6) < 1e-12);
  assert.deepEqual(recent(rows, 2).map((r) => r.prediction_id), ["m2", "m1"]);
  assert.deepEqual(upcoming(rows), [{ day: "2026-12-09", horizon: "5d", main: 1, shadow: 0 }]);
});
