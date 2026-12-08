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
}

export const CHANCE_HIT = 1 / 3; // three outcomes
export const UNIFORM_BRIER = 2 / 3; // (2/3)² + 2·(1/3)² for one-third each
export const HORIZON_ORDER = ["1d", "5d", "20d"] as const;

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
}

/** One line per model version (each serves one horizon): main models first, then by horizon and name. */
export function byModel(rows: AccuracyRow[]): ModelScore[] {
  const groups = new Map<string, AccuracyRow[]>();
  for (const r of rows) {
    const k = r.model_version_id ?? "unknown";
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  return [...groups.entries()]
    .map(([id, rs]) => ({ model_version_id: id, name: modelName(rs[0]), horizon: horizonOf(rs[0].target_row_id), is_primary: rs[0].is_primary, ...score(rs) }))
    .sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || hOrder(a.horizon) - hOrder(b.horizon) || a.name.localeCompare(b.name));
}

export interface StockScore extends Score {
  ticker: string;
}

/** Main model only, per stock, all horizons. */
export function byStock(rows: AccuracyRow[]): StockScore[] {
  const groups = new Map<string, AccuracyRow[]>();
  for (const r of rows.filter((x) => x.is_primary)) groups.set(tickerOf(r.security_id), [...(groups.get(tickerOf(r.security_id)) ?? []), r]);
  return [...groups.entries()].map(([ticker, rs]) => ({ ticker, ...score(rs) })).sort((a, b) => a.ticker.localeCompare(b.ticker));
}

export interface TrendPoint {
  day: string; // settlement day, New York
  n: number; // settled so far
  hitRate: number;
  brier: number;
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
    const points = days.map((day) => {
      const d = s.filter((r) => etDay(r.target_end_at ?? r.settled_at) === day);
      n += d.length;
      hits += d.filter((r) => r.hit === true).length;
      b += d.reduce((a, r) => a + (r.brier ?? 0), 0);
      return { day, n, hitRate: hits / n, brier: b / n };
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
