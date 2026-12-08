// OQ-109 accuracy page logic. SYNTHETIC rows (虚构), not real forecasts.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  asOf,
  brierOf,
  byModel,
  byStock,
  CHANCE_HIT,
  dayBlockCI,
  insideRange,
  MIN_SETTLED_FOR_VERDICT,
  modelName,
  recent,
  score,
  topClass,
  trend,
  UNIFORM_BRIER,
  upcoming,
  vsBaseline,
  type AccuracyRow,
} from "./accuracy.ts";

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
  baseline_probs: { outperform: 0.35, flat: 0.3, underperform: 0.35 },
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

test("baseline: Brier and pick of the class-frequency forecast, paired with the model on the same rows", () => {
  const p = { outperform: 0.35, flat: 0.3, underperform: 0.35 };
  assert.ok(Math.abs(brierOf(p, "underperform") - (0.35 ** 2 + 0.3 ** 2 + 0.65 ** 2)) < 1e-12);
  assert.ok(Math.abs(brierOf({ outperform: 1 / 3, flat: 1 / 3, underperform: 1 / 3 }, "flat") - UNIFORM_BRIER) < 1e-12);
  assert.equal(topClass(p), "outperform"); // tie goes to the earlier class, as sr.eval.metrics.predicted_class
  const rows = [
    row({ prediction_id: "a", brier: 0.6 }), // actual underperform: baseline 0.635, misses (picks outperform)
    row({ prediction_id: "b", actual: "outperform", hit: true, brier: 0.3 }), // baseline 0.635, right
    row({ prediction_id: "c", baseline_probs: null, brier: 0.1 }), // no baseline: left out of the pairing
    row({ prediction_id: "d", settled_at: null, actual: null, hit: null, brier: null }),
  ];
  const c = vsBaseline(rows)!;
  assert.equal(c.n, 2);
  assert.equal(c.hitRate, 0.5);
  assert.equal(c.baseHitRate, 0.5);
  assert.ok(Math.abs(c.brier - 0.45) < 1e-12);
  assert.ok(Math.abs(c.baseBrier - 0.635) < 1e-12);
  assert.ok(Math.abs(c.diff - (0.45 - 0.635)) < 1e-12);
  assert.equal(c.ci, null);
  assert.equal(c.verdict, "too few");
  assert.equal(vsBaseline([row({ baseline_probs: null })]), null);
  const t = trend(rows.filter((r) => r.prediction_id !== "c"));
  assert.ok(Math.abs((t[0].points[0].baseBrier ?? 0) - 0.635) < 1e-12);
  assert.equal(trend(rows)[0].points[0].baseBrier, null); // one row without a baseline: no baseline line
});

test("baseline verdict: a 95% range wholly below 0 is better, one straddling 0 is no difference", () => {
  const days = Array.from({ length: 40 }, (_, i) => `2026-11-${String((i % 20) + 1).padStart(2, "0")}`);
  const better = Array.from({ length: 40 }, (_, i) =>
    row({ prediction_id: `g${i}`, published_at: `${days[i]}T21:30:00Z`, actual: "outperform", hit: true, brier: 0.3 + (i % 3) * 0.01 }),
  );
  const g = vsBaseline(better)!;
  assert.equal(g.n, 40);
  assert.ok(g.ci && g.ci[1] < 0);
  assert.equal(g.verdict, "better");
  const mixed = better.map((r, i) => ({ ...r, brier: i % 2 ? 0.3 : 1.0 })); // mean 0.65 vs baseline 0.635
  assert.equal(vsBaseline(mixed)!.verdict, "no difference");
  const [lo, hi] = dayBlockCI([1, 2, 3, 4], ["a", "b", "c", "d"]);
  assert.ok(lo >= 1 && hi <= 4 && lo < hi);
  assert.deepEqual(dayBlockCI([1, 2, 3, 4], ["a", "b", "c", "d"]), [lo, hi]); // fixed seed: same range every render
});

test("verdict threshold mirrors config/eval_fva.yaml min_settled_for_metrics", () => {
  const yml = readFileSync(new URL("../../../config/eval_fva.yaml", import.meta.url), "utf8");
  assert.equal(Number(/^min_settled_for_metrics:\s*(\d+)/m.exec(yml)?.[1]), MIN_SETTLED_FOR_VERDICT);
});
