// SYNTHETIC fixture (虚构) for the accuracy page (OQ-109): daily-horizon forecasts of four pilot stocks with made-up
// outcomes. Includes one forecast published after the fixture clock and one settlement written after it, which the
// page must not show (CLAUDE.md time rule).
import type { AccuracyRow } from "../accuracy.ts";

const STOCKS = ["sec_nvda", "sec_amd", "sec_avgo", "sec_mu"];
const CLASSES = ["outperform", "flat", "underperform"] as const;
const MAIN = { "1d": "mdl_01M8SYNTHETICACCMAIN1D", "5d": "mdl_01M8SYNTHETICACCMAIN5D" } as const;
const MOVE_1D = "mdl_01M9SYNTHETICACCMOVE1D";
// made-up training shares of each outcome (the class_frequency baseline); the 5-day run has none, as an old run might
const BASELINE = { outperform: 0.36, flat: 0.28, underperform: 0.36 };

// [published (ET date of the 16:30 run), window end (ET date), settlement known]
const DAYS: [string, string][] = [
  ["2026-11-16", "2026-11-18"],
  ["2026-11-17", "2026-11-19"],
  ["2026-11-18", "2026-11-20"],
  ["2026-11-19", "2026-11-23"],
  ["2026-11-20", "2026-11-24"],
];

let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;

function make(o: { id: string; sec: string; h: "1d" | "5d"; model: string; primary: boolean; pub: string; end: string; settledAt: string | null; mv?: boolean }): AccuracyRow {
  const probs = [0.3 + rnd() * 0.15, 0.2 + rnd() * 0.1, 0.3 + rnd() * 0.15];
  const sum = probs.reduce((a, b) => a + b, 0);
  const p = Object.fromEntries(CLASSES.map((c, i) => [c, Math.round((probs[i] / sum) * 1000) / 1000]));
  const pick = CLASSES[probs.indexOf(Math.max(...probs))];
  const rel = Math.round((rnd() * 8 - 4) * 100) / 100;
  const actual = rel > 0.8 ? "outperform" : rel < -0.8 ? "underperform" : "flat";
  const basket = Math.round((rnd() * 6 - 3) * 100) / 100;
  const settled = o.settledAt !== null;
  const brier = CLASSES.reduce((a, c) => a + ((p[c] ?? 0) - (c === actual ? 1 : 0)) ** 2, 0);
  return {
    prediction_id: `pred_synthetic_acc_${o.id}`,
    security_id: o.sec,
    target_row_id: `tgt_close_${o.h}_v1`,
    is_primary: o.primary,
    model_version_id: o.model,
    published_at: `${o.pub}T21:30:00.000Z`,
    target_end_at: `${o.end}T21:00:00.000Z`,
    predicted_class: pick,
    probabilities: p,
    interval_method: o.mv ? "mv-0.1" : null,
    range_lo: o.mv ? -3.5 : null,
    range_hi: o.mv ? 3.5 : null,
    settled_at: o.settledAt,
    stock_pct: settled ? Math.round((basket + rel) * 100) / 100 : null,
    basket_pct: settled ? basket : null,
    rel_pp: settled ? rel : null,
    actual: settled ? actual : null,
    hit: settled ? pick === actual : null,
    brier: settled ? Math.round(brier * 1e6) / 1e6 : null,
    invalid_reason: null,
    baseline_probs: o.h === "1d" ? BASELINE : null,
  };
}

export function fixtureAccuracyRows(): AccuracyRow[] {
  seed = 7;
  const out: AccuracyRow[] = [];
  for (const [pub, end] of DAYS)
    for (const sec of STOCKS) {
      const k = `${sec.slice(4)}_${pub.slice(5).replace("-", "")}`;
      out.push(make({ id: `1d_${k}`, sec, h: "1d", model: MAIN["1d"], primary: true, pub, end, settledAt: `${end}T22:00:00.000Z` }));
      out.push(make({ id: `mv_${k}`, sec, h: "1d", model: MOVE_1D, primary: false, pub, end, settledAt: `${end}T22:00:00.000Z`, mv: true }));
    }
  for (const sec of STOCKS) {
    // open windows at the fixture clock: a 5-day forecast and a 1-day one whose settlement is written after the clock
    out.push(make({ id: `5d_${sec.slice(4)}`, sec, h: "5d", model: MAIN["5d"], primary: true, pub: "2026-11-24", end: "2026-12-02", settledAt: null }));
    out.push(make({ id: `1d_${sec.slice(4)}_late_settle`, sec, h: "1d", model: MAIN["1d"], primary: true, pub: "2026-11-27", end: "2026-12-01", settledAt: "2026-12-01T22:00:00.000Z" }));
  }
  // published after the fixture clock (2026-12-01 15:22 UTC): never shown
  out.push(make({ id: "1d_nvda_future", sec: "sec_nvda", h: "1d", model: MAIN["1d"], primary: true, pub: "2026-12-01", end: "2026-12-03", settledAt: null }));
  return out;
}
