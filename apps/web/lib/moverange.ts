// Expected-move card (OQ-106): the mv-0.1 move-size range of the daily-horizon SHADOW forecasts (OQ-100) beside its
// settled outcome. Shadow forecasts stay internal_shadow (researcher+ via RLS), never enter the main scoring or the
// forecast-vs-actual card (DC 0.7.8); this is a research view only. Pure functions so the page logic is testable.

export interface MoveRangeRow {
  prediction_id: string;
  target_row_id: string;
  model_version_id: string | null; // locked.model_version_id
  published_at: string | null;
  target_end_at: string | null;
  quantiles: Record<string, number>; // relative_pp, e.g. {p10, p50, p90}
  reference: Record<string, number> | null; // the sigma-h interval of the same forecast
  actual_pp: number | null; // reporting settlement's relative_return_pp, null while unsettled
}

export interface MoveRangeTarget {
  target_row_id: string;
  model_version_id: string;
  latest: MoveRangeRow; // newest forecast of the chosen model
  settled: MoveRangeRow[]; // newest first
  inside: number; // settled actuals inside [lowest, highest] quantile
}

const level = (k: string) => Number(k.replace(/^p/, ""));

// lowest and highest quantile keys (p10 / p90 for the configured set)
export function bounds(q: Record<string, number>): { lo: number; mid: number | null; hi: number } | null {
  const ks = Object.keys(q).filter((k) => Number.isFinite(level(k)) && Number.isFinite(q[k])).sort((a, b) => level(a) - level(b));
  if (ks.length < 2) return null;
  const m = ks.find((k) => level(k) === 50);
  return { lo: q[ks[0]], mid: m ? q[m] : null, hi: q[ks[ks.length - 1]] };
}

// nominal coverage of the outer quantiles (p10..p90 -> 0.8)
export function nominal(q: Record<string, number>): number | null {
  const ks = Object.keys(q).map(level).filter(Number.isFinite).sort((a, b) => a - b);
  return ks.length < 2 ? null : (ks[ks.length - 1] - ks[0]) / 100;
}

export function isInside(r: MoveRangeRow): boolean | null {
  const b = bounds(r.quantiles);
  return b && r.actual_pp !== null ? r.actual_pp >= b.lo && r.actual_pp <= b.hi : null;
}

// Per target: the NEWEST move model (highest ULID model_version_id; two mv-0.1 shadows exist per target, trained from
// 2018 and from 2016), its latest forecast and its settled history. Only rows published by `now` count.
export function moveTargets(rows: MoveRangeRow[], order: readonly string[], now: number): MoveRangeTarget[] {
  const out: MoveRangeTarget[] = [];
  for (const t of order) {
    const mine = rows.filter((r) => r.target_row_id === t && r.model_version_id && (!r.published_at || Date.parse(r.published_at) <= now));
    if (!mine.length) continue;
    const model = mine.map((r) => r.model_version_id!).sort().at(-1)!;
    const of = mine
      .filter((r) => r.model_version_id === model)
      .sort((a, b) => String(b.published_at ?? "").localeCompare(String(a.published_at ?? "")));
    const settled = of.filter((r) => r.actual_pp !== null);
    out.push({ target_row_id: t, model_version_id: model, latest: of[0], settled, inside: settled.filter((r) => isInside(r)).length });
  }
  return out;
}

const nums = (o: unknown): Record<string, number> | null => {
  if (!o || typeof o !== "object") return null;
  const e = Object.entries(o as Record<string, unknown>).filter(([, v]) => typeof v === "number" && Number.isFinite(v)) as [string, number][];
  return e.length ? Object.fromEntries(e) : null;
};

// a stored prediction (interval jsonb {quantiles, method, reference: {quantiles}}) -> card row
export function toMoveRow(
  p: { prediction_id: string; target_row_id: string; published_at?: string | null; target_end_at?: string | null; interval?: unknown; locked?: unknown },
  actual: number | null,
): MoveRangeRow {
  const iv = (p.interval ?? {}) as { quantiles?: unknown; reference?: { quantiles?: unknown } | null };
  const lk = (p.locked ?? {}) as { model_version_id?: unknown };
  return {
    prediction_id: p.prediction_id,
    target_row_id: p.target_row_id,
    model_version_id: typeof lk.model_version_id === "string" ? lk.model_version_id : null,
    published_at: p.published_at ?? null,
    target_end_at: p.target_end_at ?? null,
    quantiles: nums(iv.quantiles) ?? {},
    reference: nums(iv.reference?.quantiles),
    actual_pp: actual === null || actual === undefined ? null : Number(actual),
  };
}
