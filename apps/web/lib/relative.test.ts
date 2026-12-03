// SYNTHETIC bars (虚构): the chart path uses the settlement arithmetic (total-return index, weighted basket).
import assert from "node:assert/strict";
import { test } from "node:test";

import { type Bar, forecastChart, horizonSessions, latestBars, relativePath, sectorView, trIndex } from "./relative.ts";

const DAYS = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30", "2026-12-01"];
const close = (d: string) => `${d}T21:00:00.000Z`;
const bar = (sec: string, d: string, c: number, extra: Partial<Bar> = {}): Bar => ({
  security_id: sec,
  session_date: d,
  bar_version: 1,
  close: c,
  split_ratio: 1,
  dividend_cash: 0,
  official_close_ts: close(d),
  available_at: close(d),
  ...extra,
});

test("total-return index counts dividends and splits like with_index", () => {
  const rows = [bar("a", DAYS[0], 100), bar("a", DAYS[1], 99, { dividend_cash: 1 }), bar("a", DAYS[2], 25, { split_ratio: 4 })];
  const ix = trIndex(rows);
  assert.equal(ix.get(DAYS[0]), 1);
  assert.equal(ix.get(DAYS[1]), 1); // 99 + 1 cash = flat
  assert.ok(Math.abs(ix.get(DAYS[2])! - 100 / 99) < 1e-12); // 4-for-1: 25 * 4 = 100, not a -75% day
});

test("relative pp = stock % - weighted basket % (labels.relative_pp)", () => {
  const stock = [bar("s", DAYS[0], 100), bar("s", DAYS[1], 110)];
  const m = new Map([
    ["b", [bar("b", DAYS[0], 50), bar("b", DAYS[1], 55)]], // +10%
    ["c", [bar("c", DAYS[0], 20), bar("c", DAYS[1], 19)]], // -5%
  ]);
  const p = relativePath(stock, m, { b: 0.75, c: 0.25 }, DAYS[0]);
  assert.equal(p.length, 2);
  assert.ok(Math.abs(p[1].stock_pct - 10) < 1e-9);
  assert.ok(Math.abs(p[1].basket_pct - (0.75 * 10 + 0.25 * -5)) < 1e-9);
  assert.ok(Math.abs(p[1].rel_pp - (10 - 6.25)) < 1e-9);
  // a session with a missing member bar is skipped, and a base without one gives no path
  assert.equal(relativePath(stock, new Map([["b", [bar("b", DAYS[1], 55)]]]), { b: 1 }, DAYS[0]).length, 0);
});

test("newest version available at the time wins (a later correction is not read early)", () => {
  const v1 = bar("s", DAYS[0], 100);
  const v2 = bar("s", DAYS[0], 101, { bar_version: 2, available_at: "2026-11-25T00:00:00.000Z" });
  assert.equal(latestBars([v1, v2], Date.parse("2026-11-24T00:00:00.000Z")).get("s")![0].close, 100);
  assert.equal(latestBars([v1, v2], Date.parse("2026-11-26T00:00:00.000Z")).get("s")![0].close, 101);
  const late = bar("s", DAYS[1], 102, { available_at: "2026-11-30T00:00:00.000Z" });
  assert.equal(latestBars([v1, late], Date.parse("2026-11-26T00:00:00.000Z")).get("s")!.length, 1); // not yet available
});

const world = (sec: string, closes: number[]) => DAYS.map((d, i) => bar(sec, d, closes[i]));
const bars = [...world("s", [100, 101, 102, 103, 104, 105]), ...world("b", [50, 50, 50, 50, 50, 51])];

test("mid-horizon window: starts at the first close after publication, ends k sessions later", () => {
  const p = { security_id: "s", target_row_id: "tgt_close_1d_v1", published_at: "2026-11-25T21:30:00.000Z" };
  const c = forecastChart(p, bars, { b: 1 }, Date.parse("2026-12-02T00:00:00.000Z"))!;
  assert.equal(c.base, "2026-11-27");
  assert.equal(c.baseIsWindowStart, true);
  assert.equal(c.points[c.windowStartIdx!].session_date, "2026-11-27");
  assert.equal(c.points[c.windowEndIdx!].session_date, "2026-11-30");
  assert.equal(c.points[c.baseIdx].rel_pp, 0);
});

test("before the window starts the path is measured from the last close, and the window lies ahead", () => {
  const p = { security_id: "s", target_row_id: "tgt_close_5d_v1", published_at: "2026-12-01T21:30:00.000Z" };
  const c = forecastChart(p, bars, { b: 1 }, Date.parse("2026-12-02T00:00:00.000Z"))!;
  assert.equal(c.base, "2026-12-01");
  assert.equal(c.baseIsWindowStart, false);
  assert.equal(c.windowStartIdx, c.points.length); // the next session, not charted yet
  assert.equal(c.windowEndIdx, c.points.length + 5);
  assert.equal(forecastChart(p, bars, { b: 1 }, Date.parse("2026-12-02T00:00:00.000Z"), 2)!.points.length, 3); // lookback
});

test("intraday targets get the daily context only", () => {
  assert.equal(horizonSessions("tgt_regular_60m_v1"), null);
  assert.equal(horizonSessions("close_20d"), 20);
  const p = { security_id: "s", target_row_id: "tgt_regular_60m_v1", published_at: "2026-11-30T15:00:00.000Z" };
  const c = forecastChart(p, bars, { b: 1 }, Date.parse("2026-12-02T00:00:00.000Z"))!;
  assert.equal(c.base, "2026-11-27");
  assert.equal(c.windowStartIdx, null);
});

test("sector view: stock, basket and reference from the first session shown; last close and its day move", () => {
  const ref = world("r", [10, 10, 10, 10, 11, 11]);
  const v = sectorView("s", [...bars, ...ref], { b: 1 }, "r", Date.parse("2026-12-02T00:00:00.000Z"), 3)!;
  assert.equal(v.base, "2026-11-25");
  assert.deepEqual(v.points.map((p) => p.session_date), ["2026-11-25", "2026-11-27", "2026-11-30", "2026-12-01"]);
  assert.equal(v.points[0].stock_pct, 0);
  assert.ok(Math.abs(v.points[3].stock_pct - (105 / 102 - 1) * 100) < 1e-9);
  assert.ok(Math.abs(v.points[3].ref_pct! - 10) < 1e-9);
  assert.equal(v.last.session_date, "2026-12-01");
  assert.equal(v.last.close, 105);
  assert.ok(Math.abs(v.last.day_pct! - (105 / 104 - 1) * 100) < 1e-9);
  assert.ok(Math.abs(v.last.basket_day_pct! - 2) < 1e-9); // 50 -> 51
  assert.ok(Math.abs(v.last.rel_day_pp! - ((105 / 104 - 1) * 100 - 2)) < 1e-9);
  // a reference without bars leaves ref_pct empty; a close published later is not read
  assert.equal(sectorView("s", bars, { b: 1 }, "none", Date.parse("2026-12-02T00:00:00.000Z"))!.points[0].ref_pct, null);
  assert.equal(sectorView("s", bars, { b: 1 }, null, Date.parse("2026-11-30T12:00:00.000Z"))!.last.session_date, "2026-11-27");
});
