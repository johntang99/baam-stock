// Daily-forecast accuracy page (OQ-109): every published close_1d / close_5d / close_20d forecast (main model and its
// shadows) beside its reporting settlement. All of these rows are internal_shadow (researcher+ via RLS, DC 0.7.8); this
// is a research view, never a trade signal. Pure functions so the page logic is testable; `now` keeps the page from
// showing a forecast published, or a settlement written, after the time it is rendered for (CLAUDE.md time rule).

export interface AccuracyRow {
  prediction_id: string;
  security_id: string;
  target_row_id: string;
  is_primary: boolean;
  model_version_id: string | null; // locked.model_version_id
  published_at: string;
  target_end_at: string | null;
  predicted_class: string | null;
  probabilities: Record<string, number> | null;
  interval_method: string | null; // "mv-0.1" for the move models
  range_lo: number | null; // lowest quantile, relative pp
  range_hi: number | null; // highest quantile, relative pp
  settled_at: string | null; // reporting settlement; null while the window is open
  stock_pct: number | null;
  basket_pct: number | null;
  rel_pp: number | null;
  actual: string | null;
  hit: boolean | null;
  brier: number | null;
  invalid_reason: string | null;
  baseline_probs: Record<string, number> | null; // the run's class_frequency baseline: each outcome's share in training
}

export const CHANCE_HIT = 1 / 3; // three outcomes
export const UNIFORM_BRIER = 2 / 3; // (2/3)² + 2·(1/3)² for one-third each
export const HORIZON_ORDER = ["1d", "5d", "20d"] as const;
export const CLASSES = ["outperform", "flat", "underperform"] as const;
/** Mirror of config/eval_fva.yaml min_settled_for_metrics (accuracy.test.ts fails if they drift): fewer settled
 * forecasts give means only, no verdict. */
export const MIN_SETTLED_FOR_VERDICT = 30;

export const horizonOf = (targetRowId: string) => targetRowId.replace(/^tgt_close_/, "").replace(/_v\d+$/, "");
export const tickerOf = (securityId: string) => securityId.replace(/^sec_/, "").toUpperCase();

const ET_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" });
/** YYYY-MM-DD in New York for a UTC timestamp. */
export const etDay = (iso: string | null) => (iso ? ET_DAY.format(new Date(iso)) : "");

/** Rows as they were at `now`: forecasts published later are dropped, settlements written later are not yet known. */
export function asOf(rows: AccuracyRow[], now: number): AccuracyRow[] {
  return rows
    .filter((r) => Date.parse(r.published_at) <= now)
    .map((r) =>
      r.settled_at && Date.parse(r.settled_at) > now
        ? { ...r, settled_at: null, stock_pct: null, basket_pct: null, rel_pp: null, actual: null, hit: null, brier: null, invalid_reason: null }
        : r,
    );
}

export const isSettled = (r: AccuracyRow) => r.settled_at !== null && r.invalid_reason === null && r.actual !== null;
export const isPending = (r: AccuracyRow) => r.settled_at === null;

/** Lowest-to-highest range holds the settled move vs basket (move models only). */
export function insideRange(r: AccuracyRow): boolean | null {
  if (!isSettled(r) || r.range_lo === null || r.range_hi === null || r.rel_pp === null) return null;
  return r.rel_pp >= r.range_lo && r.rel_pp <= r.range_hi;
}

export function confidence(r: AccuracyRow): number | null {
  const p = r.probabilities;
  if (!p) return null;
  const v = r.predicted_class && typeof p[r.predicted_class] === "number" ? p[r.predicted_class] : Math.max(...Object.values(p));
  return Number.isFinite(v) ? v : null;
}

/** Readable name of a model: its role, what kind of shadow it is, and the end of its id to tell versions apart. */
export function modelName(r: Pick<AccuracyRow, "is_primary" | "interval_method" | "model_version_id">): string {
  const tail = r.model_version_id ? ` · …${r.model_version_id.slice(-6)}` : "";
  if (r.is_primary) return `Main model${tail}`;
  return `${r.interval_method === "mv-0.1" ? "Shadow · move model" : "Shadow"}${tail}`;
}

export interface Score {
  settled: number;
  hits: number;
  hitRate: number | null;
  brier: number | null;
  ranged: number; // settled with a move range
  inside: number;
  coverage: number | null;
  pending: number;
  meanRel: number | null;
}

export function score(rows: AccuracyRow[]): Score {
  const s = rows.filter(isSettled);
  const hits = s.filter((r) => r.hit === true).length;
  const briers = s.map((r) => r.brier).filter((b): b is number => typeof b === "number");
  const ranged = s.filter((r) => insideRange(r) !== null);
  const inside = ranged.filter((r) => insideRange(r) === true).length;
  const rels = s.map((r) => r.rel_pp).filter((x): x is number => typeof x === "number");
  return {
    settled: s.length,
    hits,
    hitRate: s.length ? hits / s.length : null,
    brier: briers.length ? briers.reduce((a, b) => a + b, 0) / briers.length : null,
    ranged: ranged.length,
    inside,
    coverage: ranged.length ? inside / ranged.length : null,
    pending: rows.filter(isPending).length,
    meanRel: rels.length ? rels.reduce((a, b) => a + b, 0) / rels.length : null,
  };
}

const hOrder = (h: string) => {
  const i = (HORIZON_ORDER as readonly string[]).indexOf(h);
  return i < 0 ? 99 : i;
};

export interface ModelScore extends Score {
  model_version_id: string;
  name: string;
  horizon: string;
  is_primary: boolean;
  base: BaselineCompare | null;
}

/** One line per model version (each serves one horizon): main models first, then by horizon and name. */
export function byModel(rows: AccuracyRow[]): ModelScore[] {
  const groups = new Map<string, AccuracyRow[]>();
  for (const r of rows) {
    const k = r.model_version_id ?? "unknown";
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  return [...groups.entries()]
    .map(([id, rs]) => ({ model_version_id: id, name: modelName(rs[0]), horizon: horizonOf(rs[0].target_row_id), is_primary: rs[0].is_primary, ...score(rs), base: vsBaseline(rs) }))
    .sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || hOrder(a.horizon) - hOrder(b.horizon) || a.name.localeCompare(b.name));
}

export interface StockScore extends Score {
  ticker: string;
  base: BaselineCompare | null;
}

/** Main model only, per stock, all horizons. */
export function byStock(rows: AccuracyRow[]): StockScore[] {
  const groups = new Map<string, AccuracyRow[]>();
  for (const r of rows.filter((x) => x.is_primary)) groups.set(tickerOf(r.security_id), [...(groups.get(tickerOf(r.security_id)) ?? []), r]);
  return [...groups.entries()].map(([ticker, rs]) => ({ ticker, ...score(rs), base: vsBaseline(rs) })).sort((a, b) => a.ticker.localeCompare(b.ticker));
}

export interface TrendPoint {
  day: string; // settlement day, New York
  n: number; // settled so far
  hitRate: number;
  brier: number;
  baseHitRate: number | null; // the baseline on the same forecasts; null unless every one has a baseline
  baseBrier: number | null;
}

/** Running share right and running mean Brier of the main model, per horizon, by settlement day. */
export function trend(rows: AccuracyRow[]): { horizon: string; points: TrendPoint[] }[] {
  const out: { horizon: string; points: TrendPoint[] }[] = [];
  for (const h of HORIZON_ORDER) {
    const s = rows.filter((r) => r.is_primary && horizonOf(r.target_row_id) === h && isSettled(r));
    if (!s.length) continue;
    const days = [...new Set(s.map((r) => etDay(r.target_end_at ?? r.settled_at)))].sort();
    let n = 0;
    let hits = 0;
    let b = 0;
    let bh = 0;
    let bb = 0;
    const full = s.every((r) => r.baseline_probs !== null);
    const points = days.map((day) => {
      const d = s.filter((r) => etDay(r.target_end_at ?? r.settled_at) === day);
      n += d.length;
      hits += d.filter((r) => r.hit === true).length;
      b += d.reduce((a, r) => a + (r.brier ?? 0), 0);
      if (full) {
        bh += d.filter(baseHit).length;
        bb += d.reduce((a, r) => a + baseBrier(r), 0);
      }
      return { day, n, hitRate: hits / n, brier: b / n, baseHitRate: full ? bh / n : null, baseBrier: full ? bb / n : null };
    });
    out.push({ horizon: h, points });
  }
  return out;
}

/** Settled forecasts, newest settlement first; main before shadows on the same stock and window. */
export function recent(rows: AccuracyRow[], limit: number): AccuracyRow[] {
  return rows
    .filter(isSettled)
    .sort(
      (a, b) =>
        String(b.target_end_at).localeCompare(String(a.target_end_at)) ||
        a.security_id.localeCompare(b.security_id) ||
        hOrder(horizonOf(a.target_row_id)) - hOrder(horizonOf(b.target_row_id)) ||
        Number(b.is_primary) - Number(a.is_primary) ||
        a.prediction_id.localeCompare(b.prediction_id),
    )
    .slice(0, limit);
}

export interface Upcoming {
  day: string;
  horizon: string;
  main: number;
  shadow: number;
}

/** Forecasts still open, by the New York day their window ends. */
export function upcoming(rows: AccuracyRow[]): Upcoming[] {
  const m = new Map<string, Upcoming>();
  for (const r of rows.filter(isPending)) {
    const day = etDay(r.target_end_at);
    const h = horizonOf(r.target_row_id);
    const k = `${day}|${h}`;
    const u = m.get(k) ?? { day, horizon: h, main: 0, shadow: 0 };
    if (r.is_primary) u.main += 1;
    else u.shadow += 1;
    m.set(k, u);
  }
  return [...m.values()].sort((a, b) => a.day.localeCompare(b.day) || hOrder(a.horizon) - hOrder(b.horizon));
}

// ---------------------------------------------------------------- the class-frequency baseline (sr.horizon.scorecard)

/** Multi-class Brier: sum over classes of (p - 1[class = outcome])². */
export function brierOf(p: Record<string, number>, outcome: string): number {
  return CLASSES.reduce((a, c) => a + ((p[c] ?? 0) - (c === outcome ? 1 : 0)) ** 2, 0);
}

/** Most likely class; ties go to the earlier class (sr.eval.metrics.predicted_class). */
export function topClass(p: Record<string, number>): string {
  return CLASSES.reduce((best, c) => ((p[c] ?? 0) > (p[best] ?? 0) ? c : best), CLASSES[0] as string);
}

const compared = (rows: AccuracyRow[]) => rows.filter((r) => isSettled(r) && r.baseline_probs !== null && typeof r.brier === "number");
const baseBrier = (r: AccuracyRow) => brierOf(r.baseline_probs!, r.actual!);
const baseHit = (r: AccuracyRow) => topClass(r.baseline_probs!) === r.actual;

export type Verdict = "better" | "worse" | "no difference" | "too few";

export interface BaselineCompare {
  n: number;
  minN: number;
  hitRate: number;
  baseHitRate: number;
  brier: number;
  baseBrier: number;
  diff: number; // model − baseline Brier; below 0 = better than the baseline
  ci: [number, number] | null; // 95 %, publish-day block bootstrap; null below minN
  verdict: Verdict;
}

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const quantile = (sorted: number[], q: number) => {
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
};

/** 95 % CI of the mean of d: resample whole publish days with replacement (forecasts made the same day move together). */
export function dayBlockCI(d: number[], days: string[], seed = 20261205, n = 2000): [number, number] {
  const blocks = new Map<string, number[]>();
  d.forEach((v, i) => blocks.set(days[i], [...(blocks.get(days[i]) ?? []), v]));
  const bs = [...blocks.values()];
  const rnd = mulberry32(seed);
  const means: number[] = [];
  for (let k = 0; k < n; k++) {
    let sum = 0;
    let cnt = 0;
    for (let j = 0; j < bs.length; j++) {
      const b = bs[Math.floor(rnd() * bs.length)];
      for (const v of b) sum += v;
      cnt += b.length;
    }
    means.push(sum / cnt);
  }
  means.sort((a, b) => a - b);
  return [quantile(means, 0.025), quantile(means, 0.975)];
}

/** The model against its baseline on the same settled forecasts (paired). Null when nothing settled has a baseline. */
export function vsBaseline(rows: AccuracyRow[], minN = MIN_SETTLED_FOR_VERDICT): BaselineCompare | null {
  const c = compared(rows);
  if (!c.length) return null;
  const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
  const d = c.map((r) => r.brier! - baseBrier(r));
  const ci = c.length >= minN ? dayBlockCI(d, c.map((r) => etDay(r.published_at))) : null;
  return {
    n: c.length,
    minN,
    hitRate: c.filter((r) => r.hit === true).length / c.length,
    baseHitRate: c.filter(baseHit).length / c.length,
    brier: mean(c.map((r) => r.brier!)),
    baseBrier: mean(c.map(baseBrier)),
    diff: mean(d),
    ci,
    verdict: ci === null ? "too few" : ci[1] < 0 ? "better" : ci[0] > 0 ? "worse" : "no difference",
  };
}

/** Main model against the baseline, per horizon (the page's headline comparison). */
export function baselineByHorizon(rows: AccuracyRow[]): { horizon: string; cmp: BaselineCompare }[] {
  return HORIZON_ORDER.flatMap((h) => {
    const cmp = vsBaseline(rows.filter((r) => r.is_primary && horizonOf(r.target_row_id) === h));
    return cmp ? [{ horizon: h, cmp }] : [];
  });
}
