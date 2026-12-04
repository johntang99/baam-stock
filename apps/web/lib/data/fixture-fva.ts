// Forecast-vs-actual fixture for the stock page card (DP 2.25; DC forecast_vs_actual, forecast_accuracy_rollups;
// D-44; AC-54). SYNTHETIC / fictional: at the fixture clock (2026-12-01 10:22 ET is before 11:00) nothing would be
// settled yet, so this fixture shows the state of 11:31 ET instead — the 10:00 slot forecast settled, the 11:30 one
// published — as the AC-54 scenario describes. Values are made up.
import type { ForecastAccuracyRollups, ForecastVsActual } from "contracts";

const SV = "contract-1.6" as const;
const STEP = 5;

function fpath(p10: number, p50: number, p90: number, minutes = 60) {
  const points = [];
  for (let m = 0; m <= minutes; m += STEP) {
    const f = Math.sqrt(m / minutes);
    points.push({ min: m, p10: +(p10 * f).toFixed(9), p50: +(p50 * f).toFixed(9), p90: +(p90 * f).toFixed(9) });
  }
  return { method: "sqrt_time_v1", unit: "relative_pp", points };
}

function apath(seed: number, end: number, upTo = 60) {
  const out = [{ min: 0, relative_pp: 0 }];
  let x = 0;
  for (let m = STEP; m <= upTo; m += STEP) {
    x = m === 60 ? end : +(x + Math.sin(seed * m) * 0.12 + (end * STEP) / 60).toFixed(6);
    out.push({ min: m, relative_pp: x });
  }
  return out;
}

export function fvaFixture(securityIds: string[]): { rows: ForecastVsActual[]; rollups: ForecastAccuracyRollups[] } {
  const rows: ForecastVsActual[] = [];
  const rollups: ForecastAccuracyRollups[] = [];
  securityIds.forEach((sec, i) => {
    const k = sec.replace("sec_", "");
    const end = [0.42, -0.18, 0.07, 0.65][i % 4];
    const hit = [true, false, true, true][i % 4];
    rows.push({
      schema_version: SV,
      prediction_id: `pred_${k}_20261201_1000_60m`,
      security_id: sec,
      session_date: "2026-12-01",
      target_id: "regular_60m",
      schedule_slot_id: "s1000",
      t0_at: "2026-12-01T15:00:02.000Z",
      target_end_at: "2026-12-01T16:00:02.000Z",
      forecast_path: fpath(-0.55, 0.12, 0.81),
      actual_path: apath(i + 1, end),
      status: "settled",
      outcome_class: end > 0.3 ? "outperform" : end < -0.3 ? "underperform" : "flat",
      hit,
      brier: hit ? 0.38 : 0.71,
      inside_p80: end >= -0.55 && end <= 0.81,
      inside_p90: null,
      residual_pp: +(end - 0.12).toFixed(9),
      abs_move_error_pp: null,
    } as ForecastVsActual);
    rows.push({
      schema_version: SV,
      prediction_id: `pred_${k}_20261201_1130_60m`,
      security_id: sec,
      session_date: "2026-12-01",
      target_id: "regular_60m",
      schedule_slot_id: "s1130",
      t0_at: "2026-12-01T16:30:01.000Z",
      target_end_at: "2026-12-01T17:30:01.000Z",
      forecast_path: fpath(-0.62, -0.04, 0.58),
      actual_path: [],
      status: "published",
      outcome_class: null,
      hit: null,
      brier: null,
      inside_p80: null,
      inside_p90: null,
      residual_pp: null,
      abs_move_error_pp: null,
    } as ForecastVsActual);
    const base = {
      schema_version: SV,
      security_id: sec,
      target_id: "regular_60m",
      group_key: "all",
      n_abstained: 0,
      n_unsettleable: 0,
      calibration_bins: [],
      model_version_ids: ["mdl_fixture_v1"],
      computed_at: "2026-12-01T16:01:05.000Z",
    };
    // n_settled < 30 -> metrics null ("Insufficient sample", fva-0.1 min_settled_for_metrics)
    const nulls = { hit_rate: null, brier: null, bss_class_frequency: null, coverage_p80: null, coverage_p90: null, mean_interval_width_pp: null, mean_residual_pp: null, mean_abs_residual_pp: null };
    rollups.push({ ...base, window: "session", n_published: 2, n_settled: 1, ...nulls } as ForecastAccuracyRollups);
    rollups.push({ ...base, window: "rolling_20d", n_published: 38, n_settled: 34, ...nulls, hit_rate: [0.53, 0.47, 0.56, 0.5][i % 4], brier: 0.62, coverage_p80: 0.79, mean_abs_residual_pp: 0.41 } as ForecastAccuracyRollups);
  });
  return { rows, rollups };
}

/** Replay path of the example forecast pred_nvda_20261201_1520_60m (published 10:20 ET, settled +0.24pp, outperform):
 * SYNTHETIC (虚构). Kept apart from fvaFixture() so the stock page's slot card is unchanged. */
export function replayFvaRows(): ForecastVsActual[] {
  return [
    {
      schema_version: SV,
      prediction_id: "pred_nvda_20261201_1520_60m",
      security_id: "sec_nvda",
      session_date: "2026-12-01",
      target_id: "regular_60m",
      schedule_slot_id: null,
      t0_at: "2026-12-01T15:20:02.000Z",
      target_end_at: "2026-12-01T16:20:02.000Z",
      forecast_path: fpath(-0.35, 0.06, 0.48),
      actual_path: apath(7, 0.24),
      status: "settled",
      outcome_class: "outperform",
      hit: true,
      brier: 0.5798,
      inside_p80: true,
      inside_p90: null,
      residual_pp: 0.18,
      abs_move_error_pp: null,
    } as ForecastVsActual,
  ];
}
