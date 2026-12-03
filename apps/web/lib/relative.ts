// Daily relative performance of a security against its peer basket, for the forecast detail chart. Same arithmetic as
// the mid-horizon settlement (services/py/sr/horizon/bars.py with_index, labels.py relative_pp): a total-return index
// per security, growth = (close * split_ratio + dividend_cash) / previous close; stock % and the weighted basket % are
// measured from a base session; relative pp = stock % - basket %. Display only: nothing here feeds a model.
import type { DailyBars } from "contracts";

export type Bar = Pick<DailyBars, "security_id" | "session_date" | "bar_version" | "close" | "split_ratio" | "dividend_cash" | "official_close_ts" | "available_at">;

export interface RelPoint {
  session_date: string;
  official_close_ts: string;
  stock_pct: number;
  basket_pct: number;
  rel_pp: number;
}

/** Newest bar version per (security, session) that was available at `at`, sorted by session. */
export function latestBars(bars: Bar[], at: number): Map<string, Bar[]> {
  const best = new Map<string, Bar>();
  for (const b of bars) {
    if (Date.parse(b.available_at) > at) continue;
    const k = `${b.security_id}|${b.session_date}`;
    const cur = best.get(k);
    if (!cur || b.bar_version > cur.bar_version) best.set(k, b);
  }
  const out = new Map<string, Bar[]>();
  for (const b of best.values()) {
    const list = out.get(b.security_id) ?? [];
    list.push(b);
    out.set(b.security_id, list);
  }
  for (const list of out.values()) list.sort((a, b) => a.session_date.localeCompare(b.session_date));
  return out;
}

/** Total-return index by session (1.0 at the first bar). */
export function trIndex(rows: Bar[]): Map<string, number> {
  const out = new Map<string, number>();
  let level = 1;
  rows.forEach((b, i) => {
    if (i > 0) level *= (Number(b.close) * Number(b.split_ratio) + Number(b.dividend_cash)) / Number(rows[i - 1].close);
    out.set(b.session_date, level);
  });
  return out;
}

/** Stock %, basket % and relative pp from `base` for every session where the stock and every basket member have a bar. */
export function relativePath(stock: Bar[], members: Map<string, Bar[]>, weights: Record<string, number>, base: string): RelPoint[] {
  const s = trIndex(stock);
  const m = new Map(Object.keys(weights).map((c) => [c, trIndex(members.get(c) ?? [])]));
  const wsum = Object.values(weights).reduce((a, b) => a + b, 0);
  const complete = (d: string) => s.has(d) && [...m.values()].every((x) => x.has(d));
  if (!complete(base) || wsum <= 0) return [];
  const out: RelPoint[] = [];
  for (const b of stock) {
    const d = b.session_date;
    if (!complete(d)) continue;
    const stock_pct = (s.get(d)! / s.get(base)! - 1) * 100;
    let basket = 0;
    for (const [c, w] of Object.entries(weights)) basket += w * (m.get(c)!.get(d)! / m.get(c)!.get(base)! - 1);
    const basket_pct = (basket / wsum) * 100;
    out.push({ session_date: d, official_close_ts: b.official_close_ts, stock_pct, basket_pct, rel_pp: stock_pct - basket_pct });
  }
  return out;
}

/** k for the mid-horizon targets (tgt_close_Nd_v1 / close_Nd); null for intraday targets. */
export function horizonSessions(target: string): number | null {
  const m = /close_(\d+)d/.exec(target);
  return m ? Number(m[1]) : null;
}

export interface ForecastChartModel {
  points: RelPoint[];
  base: string; // the session the path is measured from (0 pp)
  baseIsWindowStart: boolean; // false: the window has not started yet, so the path is measured from the last close before it
  baseIdx: number;
  k: number | null;
  windowStartIdx: number | null; // index on the session axis (may lie beyond the last point)
  windowEndIdx: number | null;
}

/**
 * The chart model of one forecast: `lookback` sessions before the base plus every session after it. Mid-horizon window
 * (settlement rule): start = first official close after published_at, end = k sessions later. Intraday targets get
 * the daily context only (base = last close before publication, no window).
 */
export function forecastChart(
  p: { security_id: string; published_at?: string | null; target_row_id: string },
  bars: Bar[],
  weights: Record<string, number>,
  at: number,
  lookback = 60,
): ForecastChartModel | null {
  const L = latestBars(bars, at);
  const stock = L.get(p.security_id) ?? [];
  if (!stock.length || !p.published_at) return null;
  const pub = Date.parse(p.published_at);
  const k = horizonSessions(p.target_row_id);
  const first = stock.find((b) => Date.parse(b.official_close_ts) > pub);
  const before = stock.filter((b) => Date.parse(b.official_close_ts) <= pub).at(-1);
  const baseIsWindowStart = k != null && first != null;
  const base = baseIsWindowStart ? first!.session_date : before?.session_date;
  if (!base) return null;
  const all = relativePath(stock, L, weights, base);
  const i = all.findIndex((x) => x.session_date === base);
  if (i < 0) return null;
  const points = all.slice(Math.max(0, i - lookback));
  const baseIdx = points.findIndex((x) => x.session_date === base);
  const windowStartIdx = k == null ? null : baseIsWindowStart ? baseIdx : baseIdx + 1;
  return { points, base, baseIsWindowStart, baseIdx, k, windowStartIdx, windowEndIdx: windowStartIdx == null || k == null ? null : windowStartIdx + k };
}
