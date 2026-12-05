"""Offline experiment (OQ-98): calibration method x training pool for the daily horizons. Research only.

Nothing is registered, deployed or published: models are fitted in memory and scored. For each target, on ONE
dataset (all covered securities, so every variant is scored on identical rows):

  pool      pilots (NVDA, AMD, AVGO, MU — what the live models train on) | pooled (every security in the dataset)
  C         L2 strength of the multinomial logit (0.5 = live; smaller = stronger shrinkage)
  calib     isotonic (live: per-class isotonic, renormalised, 1 % floor) | platt (per-class sigmoid) |
            temperature (one scalar on the log-probabilities) | shrink (temperature, then a weight w toward the
            train class frequencies) | raw (no calibration)

Calibrators are fitted on the calibration split only; the variant is CHOSEN on the validation split; the holdout
(the last 2 years) is reported for every variant, primary (non-overlapping) rows only, Brier and the paired
difference vs class_frequency with a calendar-month block bootstrap 95 % CI (as horizon-0.1).

    uv run python scripts/horizon_calibration_experiment.py ds_close_1d ds_close_5d ds_close_20d [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

from sr.db import connect
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.horizon.features import names
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

PILOTS = {"sec_nvda", "sec_amd", "sec_avgo", "sec_mu"}
FEATURES = "hz-0.2"  # the live models' feature set
FLOOR = 0.01  # config/train.yaml calibration.prob_floor (OQ-83)
SEED = 20261130
N_BOOT = 2000


def y_of(f: pd.DataFrame) -> np.ndarray:
    return f["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)


def floored(p: np.ndarray) -> np.ndarray:
    q = np.maximum(p, FLOOR)
    return np.asarray(q / q.sum(axis=1, keepdims=True), dtype=float)


def softmax_t(p: np.ndarray, t: float) -> np.ndarray:
    z = np.log(np.clip(p, 1e-9, 1.0)) / t
    z -= z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return np.asarray(e / e.sum(axis=1, keepdims=True), dtype=float)


def brier_rows(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.asarray(((p - np.eye(3)[y]) ** 2).sum(axis=1), dtype=float)


def fit_calib(kind: str, raw_cal: np.ndarray, y_cal: np.ndarray, freq: np.ndarray) -> Any:
    """Returns a function raw -> calibrated probabilities."""
    if kind == "raw":
        return lambda p: p
    if kind in ("isotonic", "platt"):
        cal = Calibrator.fit(
            raw_cal, y_cal, isotonic_min_rows=0 if kind == "isotonic" else 10**9, floor=FLOOR
        )
        return cal.transform
    oh = np.eye(3)[y_cal]
    t = float(
        minimize_scalar(
            lambda t: -np.log((softmax_t(raw_cal, t) * oh).sum(axis=1) + 1e-12).mean(),
            bounds=(0.05, 50.0),
            method="bounded",
        ).x
    )
    if kind == "temperature":
        return lambda p, t=t: floored(softmax_t(p, t))
    pt = softmax_t(raw_cal, t)
    w = float(
        minimize_scalar(
            lambda w: brier_rows(w * pt + (1 - w) * freq, y_cal).mean(), bounds=(0.0, 1.0), method="bounded"
        ).x
    )
    return lambda p, t=t, w=w: floored(w * softmax_t(p, t) + (1 - w) * freq)


def paired(p: np.ndarray, ref: np.ndarray, y: np.ndarray, months: list[str]) -> dict[str, Any]:
    d = brier_rows(p, y) - brier_rows(ref, y)
    e, lo, hi = index_bootstrap(len(y), months, lambda ix: float(d[ix].mean()), SEED, N_BOOT, 0.95)
    bm, br = brier_rows(p, y), brier_rows(ref, y)
    return {
        "n": len(y),
        "brier": round(float(bm.mean()), 4),
        "brier_class_freq": round(float(br.mean()), 4),
        "diff": round(e, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "bss": round(float(1 - bm.sum() / br.sum()), 4),
        "hit_rate": round(float((p.argmax(axis=1) == y).mean()), 4),
    }


def shape(p: np.ndarray) -> dict[str, float]:
    """How the forecasts look: distinct probability vectors, extremes, spread."""
    return {
        "distinct_vectors_pct": round(100 * len(np.unique(p.round(4), axis=0)) / max(len(p), 1), 1),
        "share_any_class_le_2pct": round(float((p.min(axis=1) <= 0.02).mean()), 3),
        "max_prob_p95": round(float(np.quantile(p.max(axis=1), 0.95)), 3),
        "max_prob_mean": round(float(p.max(axis=1).mean()), 3),
    }


def run(conn: Any, ds: str) -> dict[str, Any]:
    row, frame = load_dataset(conn, ds)
    target = str(row["target_id"])
    feats = names(FEATURES)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
    tr_all, cal_all = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    val = kept[(kept["split"] == "validation") & kept["primary"].astype(bool)]
    hold = kept[(kept["split"] == "holdout") & kept["primary"].astype(bool)]
    out: dict[str, Any] = {"dataset": ds, "target": target, "securities": sorted(kept["security_id"].unique()),
                           "rows": {"train": len(tr_all), "calibration": len(cal_all), "validation": len(val),
                                    "holdout": len(hold)}, "variants": []}  # fmt: skip
    for pool in ("pilots", "pooled"):
        tr, cal = tr_all, cal_all
        if pool == "pilots":
            tr, cal = tr[tr["security_id"].isin(PILOTS)], cal[cal["security_id"].isin(PILOTS)]
        freq = np.asarray([float((tr["label"] == c).mean()) for c in CLASSES])
        for C in (0.5, 0.01):
            model = fit_logit(tr, feats, C, 2000, SEED)
            raw_cal = model.raw_proba(design(cal, feats))
            for kind in ("isotonic", "platt", "temperature", "shrink", "raw"):
                f = fit_calib(kind, raw_cal, y_of(cal), freq)
                v: dict[str, Any] = {"pool": pool, "C": C, "calib": kind}
                for name, part in (("validation", val), ("holdout", hold)):
                    p = f(model.raw_proba(design(part, feats)))
                    ref = np.tile(freq, (len(part), 1))
                    y = y_of(part)
                    months = [str(d)[:7] for d in part["session_date"]]
                    v[name] = paired(p, ref, y, months) | shape(p)
                    if name == "holdout":
                        v["holdout_by_group"] = {}
                        for g, m in (("pilots", part["security_id"].isin(PILOTS)),
                                     ("batch3", ~part["security_id"].isin(PILOTS))):  # fmt: skip
                            mk = m.to_numpy()
                            if mk.sum() >= 10:
                                v["holdout_by_group"][g] = paired(
                                    p[mk], ref[mk], y[mk], [months[i] for i in np.flatnonzero(mk)]
                                )
                out["variants"].append(v)
                print(f"{target} {pool:6} C={C:<5} {kind:11} val {v['validation']['diff']:+.4f} "
                      f"hold {v['holdout']['diff']:+.4f} {v['holdout']['ci95']} distinct "
                      f"{v['holdout']['distinct_vectors_pct']}% extreme {v['holdout']['share_any_class_le_2pct']}",
                      file=sys.stderr)  # fmt: skip
    best = min(out["variants"], key=lambda v: v["validation"]["diff"])
    out["chosen_on_validation"] = {k: best[k] for k in ("pool", "C", "calib")}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    with connect() as conn:
        res = [run(conn, d) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        open(a.out, "w").write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
