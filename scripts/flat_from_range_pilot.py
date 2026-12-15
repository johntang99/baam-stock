"""PDCA cycle 1 (2026-12-15): the "flat" probability from the move-size model. Research only; read-only.

PRE-REGISTERED (written before any result was seen)
  Hypothesis. For close_1d, close_5d and close_20d, the main model's flat probability can be improved with the mv-0.1
  move-size model (the only part with demonstrated skill, OQ-99/OQ-100). Flat means |relative move| <= the flat band
  (0.25 x sigma-h-0.1, horizon.yaml threshold), so the move model implies P(flat) = P(|y| <= band) directly.
  Variants, each compared with the hz-0.2 Platt main model (as trained in production) on the same rows:
    A_emp  P(flat) := P(|z| <= band / scale), z = y / scale on the calibration split (the mv-0.1 scale x its empirical
           calibration distribution); outperform / underperform keep the main model's ratio and fill the rest.
    A_q3   as A_emp, but the distribution is only the three stored mv-0.1 quantiles p10 / p50 / p90, the CDF linearly
           interpolated through them (linear extrapolation outside, clipped to [0, 1]).
    B      second-stage multinomial logit on [log p_out/p_flat, log p_under/p_flat, log(scale / band)], fitted on the
           validation split (the main model uses train + calibration). Also reported against the same second stage
           WITHOUT the width input (B0), to separate the width effect from simple re-calibration.
  Success rule (horizon-0.1 style): paired Brier difference variant - main < 0 on the 2-year holdout, primary
  (non-overlapping) rows, with the calendar-month block bootstrap 95 % CI excluding 0. Any fitting uses
  train / calibration / validation only; the holdout is scored once. Datasets: the 2016 pooled close_1d / 5d / 20d
  datasets (production ids ds_01M94R9N7J6YP9YMZ8WCGNJB6R / ds_01M94RQ42FAHRM97T2VAHECZMP / ds_01M94S4F57CMPQTXP5TNEQZAZA;
  the local real-data database holds equivalents with the same range 2016-01-04 -> 2026-12-04).
  Also reported: flat calibration (mean predicted vs realised flat share by decile of predicted flat, main and A_emp)
  and the mv-0.1 p10-p90 coverage on the holdout. With 3 variants x 3 horizons, one pass at the 95 % level is weak
  evidence on its own; the result goes to a live shadow before any promotion.

    DIRECT_URL=postgresql://postgres@127.0.0.1:55432/realdata uv run python scripts/flat_from_range_pilot.py \
        ds_1d ds_5d ds_20d --out data/research/flat_from_range.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.db import connect
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.evidence.filings import calendar_path, event_times_from_calendar
from sr.horizon import move as mv
from sr.horizon.features import names
from sr.horizon.labels import sessions_of
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

SEED = 20261215
N_BOOT = 2000
QUANTS = {"p10": 0.10, "p50": 0.50, "p90": 0.90}


def _y(f: pd.DataFrame) -> np.ndarray:
    return f["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)


def brier_rows(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.asarray(((p - np.eye(3)[y]) ** 2).sum(axis=1), dtype=float)


def ci(d: np.ndarray, months: list[str]) -> dict[str, Any]:
    e, lo, hi = index_bootstrap(len(d), months, lambda ix: float(d[ix].mean()), SEED, N_BOOT, 0.95)
    return {"diff": round(e, 5), "ci95": [round(lo, 5), round(hi, 5)],
            "verdict": "better" if hi < 0 else "worse" if lo > 0 else "no difference"}  # fmt: skip


def with_flat(p: np.ndarray, pf: np.ndarray, floor: float) -> np.ndarray:
    """Replace the flat column; outperform / underperform keep their ratio. Floor and renormalise as production."""
    pf = np.clip(pf, floor, 1 - 2 * floor)
    side = p[:, 0] + p[:, 2]
    out = np.column_stack([(1 - pf) * p[:, 0] / side, pf, (1 - pf) * p[:, 2] / side])
    out = np.maximum(out, floor)
    return np.asarray(out / out.sum(axis=1, keepdims=True), dtype=float)


def cdf_q3(x: np.ndarray, q: dict[str, float]) -> np.ndarray:
    """CDF through (p10, .1), (p50, .5), (p90, .9), linear, extrapolated with the end segments, clipped."""
    xs = np.array([q["p10"], q["p50"], q["p90"]])
    ps = np.array([0.1, 0.5, 0.9])
    lo_slope = (ps[1] - ps[0]) / (xs[1] - xs[0])
    hi_slope = (ps[2] - ps[1]) / (xs[2] - xs[1])
    out = np.interp(x, xs, ps)
    out = np.where(x < xs[0], ps[0] + (x - xs[0]) * lo_slope, out)
    out = np.where(x > xs[2], ps[2] + (x - xs[2]) * hi_slope, out)
    return np.asarray(np.clip(out, 0.0, 1.0), dtype=float)


def deciles(pf: np.ndarray, flat: np.ndarray) -> list[dict[str, Any]]:
    edges = np.quantile(pf, np.linspace(0, 1, 11))
    b = np.clip(np.searchsorted(edges, pf, side="right") - 1, 0, 9)
    return [{"decile": i + 1, "n": int((b == i).sum()), "pred_flat": round(float(pf[b == i].mean()), 4),
             "real_flat": round(float(flat[b == i].mean()), 4)} for i in range(10) if (b == i).any()]  # fmt: skip


def run(conn: Any, ds: str, times: pd.DataFrame) -> dict[str, Any]:
    mc = load("horizon")["model"]
    thr_k = float(load("horizon")["threshold"]["k"])
    floor = float(load("train")["calibration"].get("prob_floor", 0.0))
    row, frame = load_dataset(conn, ds)
    target = str(row["target_id"])
    k = sessions_of(target)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
    feats = names("hz-0.2")

    # main model exactly as production trains it (train fit, Platt on calibration, prob floor)
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    main = fit_logit(tr, feats, float(mc["C"]), int(mc["max_iter"]), SEED)
    main.calibrator = Calibrator.fit(main.raw_proba(design(cal, feats)), _y(cal), 2**62, floor)

    # mv-0.1 as production trains it (train fit, multipliers on calibration)
    kx = mv.add_training_inputs(conn, kept, k, times, datetime.now(UTC))
    trx, calx = kx[kx["split"] == "train"], kx[kx["split"] == "calibration"]
    mm = mv.fit(trx, calx, QUANTS)
    s_cal = mv.scale(mm, calx, calx["sigma_hat_pp"])
    z_cal = calx["relative_pp"].astype(float).to_numpy() / s_cal
    z_cal = np.sort(np.abs(z_cal[np.isfinite(z_cal)]))

    def prep(split: str) -> pd.DataFrame:
        p = kx[(kx["split"] == split) & kx["primary"].astype(bool) & kx["label"].notna()].reset_index(
            drop=True
        )
        p = p[p["sigma_hat_pp"].astype(float) > 0].reset_index(drop=True)
        p["scale"] = mv.scale(mm, p, p["sigma_hat_pp"])
        out: pd.DataFrame = p[np.isfinite(p["scale"])].reset_index(drop=True)
        return out

    val, hold = prep("validation"), prep("holdout")

    def variants(p: pd.DataFrame) -> dict[str, np.ndarray]:
        pm = main.proba(design(p, feats))
        band = thr_k * p["sigma_hat_pp"].astype(float).to_numpy()
        r = band / p["scale"].to_numpy()
        pf_emp = np.searchsorted(z_cal, r, side="right") / len(z_cal)
        pf_q3 = cdf_q3(r, mm["multipliers"]) - cdf_q3(-r, mm["multipliers"])
        return {"main": pm, "A_emp": with_flat(pm, pf_emp, floor), "A_q3": with_flat(pm, pf_q3, floor),
                "_width": np.log(p["scale"].to_numpy() / band)}  # fmt: skip

    def second(p: pd.DataFrame, v: dict[str, np.ndarray]) -> pd.DataFrame:
        pm = np.clip(v["main"], 1e-6, 1.0)
        return p.assign(
            f_lo=np.log(pm[:, 0] / pm[:, 1]), f_lu=np.log(pm[:, 2] / pm[:, 1]), f_width=v["_width"]
        )

    vv, vh = variants(val), variants(hold)
    sv, sh = second(val, vv), second(hold, vh)
    b0 = fit_logit(sv, ["lo", "lu"], float(mc["C"]), int(mc["max_iter"]), SEED)
    b1 = fit_logit(sv, ["lo", "lu", "width"], float(mc["C"]), int(mc["max_iter"]), SEED)
    vh["B0"] = b0.proba(design(sh, ["lo", "lu"]))
    vh["B"] = b1.proba(design(sh, ["lo", "lu", "width"]))

    y = _y(hold)
    months = [str(d)[:7] for d in hold["session_date"]]
    freq = np.asarray([float((tr["label"] == c).mean()) for c in CLASSES])
    br = {n: brier_rows(p, y) for n, p in vh.items() if not n.startswith("_")}
    br["class_frequency"] = brier_rows(np.tile(freq, (len(y), 1)), y)
    br["cf_flat"] = brier_rows(with_flat(np.tile(freq, (len(y), 1)), vh["A_emp"][:, 1], floor), y)
    flat = (y == 1).astype(float)
    yv = hold["relative_pp"].astype(float).to_numpy()
    q = {n: float(m) * hold["scale"].to_numpy() for n, m in mm["multipliers"].items()}
    passed = [n for n in ("A_emp", "A_q3", "B") if ci(br[n] - br["main"], months)["verdict"] == "better"]
    return {
        "dataset": ds, "target": target, "horizon_sessions": k,
        "rows": {"train": len(tr), "calibration": len(cal), "validation_primary": len(val),
                 "holdout_primary": len(hold), "holdout_months": len(set(months))},
        "holdout_range": [str(hold["session_date"].min()), str(hold["session_date"].max())],
        "brier_holdout": {n: round(float(b.mean()), 5) for n, b in br.items()},
        "vs_main": {n: ci(br[n] - br["main"], months) for n in ("A_emp", "A_q3", "B0", "B")},
        "B_vs_B0 (width effect)": ci(br["B"] - br["B0"], months),
        "main_vs_class_frequency": ci(br["main"] - br["class_frequency"], months),
        # exploratory (not pre-registered): against the baseline, and the baseline with the move-model flat
        "exploratory": {
            "A_emp_vs_class_frequency": ci(br["A_emp"] - br["class_frequency"], months),
            "cf_with_range_flat_vs_class_frequency": ci(br["cf_flat"] - br["class_frequency"], months),
        },
        "B_width_coef_out_flat_under": [round(float(c[2]), 4) for c in b1.coef],
        "flat_share_holdout": round(float(flat.mean()), 4),
        "mean_pred_flat": {n: round(float(vh[n][:, 1].mean()), 4) for n in ("main", "A_emp", "A_q3", "B")},
        "flat_calibration_deciles": {"main": deciles(vh["main"][:, 1], flat), "A_emp": deciles(vh["A_emp"][:, 1], flat)},
        "mv_coverage_p10_p90_holdout": round(float(((yv >= q["p10"]) & (yv <= q["p90"])).mean()), 4),
        "verdict": "pass" if passed else "fail", "passed_variants": passed,
    }  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    times = event_times_from_calendar(pd.read_parquet(calendar_path()))
    with connect() as conn:
        res = [run(conn, d, times) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
