// Map a prediction and its reporting settlement (contracts types) to an accuracy row (OQ-109).
import type { Predictions, PredictionSettlements } from "contracts";

import type { AccuracyRow } from "./accuracy.ts";
import { bounds } from "./moverange.ts";

type P = Pick<Predictions, "prediction_id" | "security_id" | "target_row_id" | "is_primary" | "published_at" | "target_end_at" | "predicted_class" | "probabilities" | "interval" | "locked">;
type S = Pick<PredictionSettlements, "prediction_id" | "settled_at" | "stock_return_pct" | "benchmark_return_pct" | "relative_return_pp" | "outcome_class" | "hit" | "brier" | "invalid_reason">;

const num = (v: unknown): number | null => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));

/** `baseline`: class_frequency of the forecast run's baseline model (prediction_runs → model_versions), or null. */
export function toAccuracyRow(p: P, s: S | null, baseline: Record<string, unknown> | null = null): AccuracyRow {
  const iv = (p.interval ?? null) as { method?: string; quantiles?: Record<string, number> } | null;
  const b = iv?.quantiles ? bounds(Object.fromEntries(Object.entries(iv.quantiles).map(([k, v]) => [k, Number(v)]))) : null;
  const probs = (p.probabilities ?? null) as Record<string, number> | null;
  return {
    prediction_id: p.prediction_id,
    security_id: p.security_id,
    target_row_id: p.target_row_id,
    is_primary: p.is_primary,
    model_version_id: ((p.locked ?? {}) as { model_version_id?: string }).model_version_id ?? null,
    published_at: String(p.published_at),
    target_end_at: p.target_end_at ?? null,
    predicted_class: p.predicted_class ?? null,
    probabilities: probs ? Object.fromEntries(Object.entries(probs).map(([k, v]) => [k, Number(v)])) : null,
    interval_method: iv?.method ?? null,
    range_lo: b ? b.lo : null,
    range_hi: b ? b.hi : null,
    settled_at: s?.settled_at ?? null,
    stock_pct: num(s?.stock_return_pct),
    basket_pct: num(s?.benchmark_return_pct),
    rel_pp: num(s?.relative_return_pp),
    actual: s?.outcome_class ?? null,
    hit: s?.hit ?? null,
    brier: num(s?.brier),
    invalid_reason: s?.invalid_reason ?? null,
    baseline_probs: baseline ? Object.fromEntries(Object.entries(baseline).map(([k, v]) => [k, Number(v)])) : null,
  };
}
