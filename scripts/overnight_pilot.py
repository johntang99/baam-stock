"""Overnight-move inputs for the daily 1-day forecast: does the close-to-open move help? (OQ-111; research only).

The 23/5 overnight session (20:00-04:00 ET) is on the consolidated feed only from 2026-12-07, so there is no history to
train on. Its closest proxy with years of history is the move from one official close to the next official open
(after-hours + overnight + pre-market), from the daily bars we already hold. Two uses are tested against the main
model's inputs (hz-0.2), on the close_1d dataset (window = first close after the 16:30 publish -> the next close):

  split   - the 16:30 forecast of session D also gets D's move split in two, close(D-1)->open(D) and open(D)->close(D),
            each vs the basket, for D and summed over the last 5 sessions. All known at 16:30 D: usable today.
  preopen - a hypothetical update before the open of D+1 for the same window (it starts at the close of D+1, so an
            update at 09:25 is still a forecast). Input: the close(D)->open(D+1) move vs the basket. The official open
            stands in for the 09:25 pre-market price, so this is an UPPER BOUND on what such an update could gain.

Fit on the dataset's train split (logit, config C), Platt-calibrated on its calibration split, scored on validation +
holdout. Paired Brier difference vs the hz-0.2 inputs with a calendar-month block bootstrap 95 % CI (as horizon-0.1).
Read-only: nothing is written to any database. Run against a database holding the dataset and daily bars, e.g.
DIRECT_URL=postgresql://postgres@127.0.0.1:55432/realdata uv run python scripts/overnight_pilot.py ds_… [--out FILE]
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
from sr.horizon.bars import load_bars
from sr.horizon.features import names
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

SEED = 20261208
N_BOOT = 2000
SPLIT = ["gap_rel_1d", "intra_rel_1d", "gap_rel_5d", "intra_rel_5d"]
PREOPEN = ["next_gap_rel"]


def legs(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per session x security: the close(D-1)->open(D) return (split and dividend adjusted, as sr.horizon.bars
    with_index) and the open(D)->close(D) return. Their product is the day's total return."""
    f = bars.sort_values(["security_id", "session_date"]).reset_index(drop=True)
    prev = f.groupby("security_id")["close"].shift(1)
    f["gap"] = (f["open"] * f["split_ratio"] + f["dividend_cash"]) / prev - 1.0
    f["intra"] = f["close"] / f["open"] - 1.0
    bad = (f["open"] <= 0) | f["open"].isna()
    f.loc[bad, ["gap", "intra"]] = np.nan
    gap = f.pivot(index="session_date", columns="security_id", values="gap").sort_index()
    intra = f.pivot(index="session_date", columns="security_id", values="intra").sort_index()
    return gap, intra


def rel(leg: pd.DataFrame, sec: str, w: dict[str, float]) -> pd.Series:
    """The security's leg minus its basket's weighted leg, pp (all basket members needed, as bar_features)."""
    ws = pd.Series(w) / sum(w.values())
    cols = [c for c in ws.index if c in leg.columns]
    basket = (leg[cols] * ws[cols]).sum(axis=1, min_count=len(cols))
    return (leg[sec] - basket) * 100


def overnight_features(
    gap: pd.DataFrame, intra: pd.DataFrame, weights: dict[str, dict[str, float]]
) -> pd.DataFrame:
    out = []
    for sec, w in weights.items():
        if sec not in gap.columns:
            continue
        g, i = rel(gap, sec, w), rel(intra, sec, w)
        f = pd.DataFrame({"f_gap_rel_1d": g, "f_intra_rel_1d": i,
                          "f_gap_rel_5d": g.rolling(5).sum(), "f_intra_rel_5d": i.rolling(5).sum(),
                          "f_next_gap_rel": g.shift(-1)})  # fmt: skip
        f["security_id"] = sec
        out.append(f.rename_axis("session_date").reset_index())
    return pd.concat(out, ignore_index=True)


def _y(f: pd.DataFrame) -> np.ndarray:
    return f["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)


def brier_rows(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.asarray(((p - np.eye(3)[y]) ** 2).sum(axis=1), dtype=float)


def ci(d: np.ndarray, months: list[str]) -> dict[str, Any]:
    e, lo, hi = index_bootstrap(len(d), months, lambda ix: float(d[ix].mean()), SEED, N_BOOT, 0.95)
    return {"diff": round(e, 5), "ci95": [round(lo, 5), round(hi, 5)],
            "verdict": "better" if hi < 0 else "worse" if lo > 0 else "no difference"}  # fmt: skip


def run(ds: str) -> dict[str, Any]:
    from sr.snapshot.builder import benchmark_version

    mc = load("horizon")["model"]
    with connect() as conn:
        row, frame = load_dataset(conn, ds)
        target = str(row["target_id"])
        if target != "close_1d":
            raise SystemExit(f"{ds} is {target}; this study is for close_1d windows")
        secs = sorted(frame["security_id"].unique())
        end = max(frame["session_date"])
        weights = {s: benchmark_version(conn, s, end)[1] for s in secs}
        universe = sorted(set(secs) | {c for w in weights.values() for c in w})
        bars = load_bars(conn, universe, min(frame["session_date"]), end, datetime.now(UTC))
    gap, intra = legs(bars)
    of = overnight_features(gap, intra, weights)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna() & frame["label"].notna()]
    kept = kept[kept["sigma_hat_pp"].astype(float) > 0].merge(
        of, on=["security_id", "session_date"], how="left"
    )
    # the pre-open proxy must be the open of the session whose close starts the window (labels: first close after
    # the 16:30 publish); a row where it is not (calendar gap in the bars) gets no value
    sess = list(gap.index)
    pos = {d: i for i, d in enumerate(sess)}
    ok = [pos.get(d) is not None and pos[d] + 1 < len(sess) and sess[pos[d] + 1] == ws
          for d, ws in zip(kept["session_date"], kept["window_start"], strict=True)]  # fmt: skip
    kept.loc[~np.asarray(ok), "f_next_gap_rel"] = np.nan
    base = names("hz-0.2")
    sets = {"hz-0.2 (main model inputs)": base, "+ split day (usable at 16:30)": base + SPLIT,
            "+ next open gap (pre-open update, upper bound)": base + PREOPEN,
            "+ both": base + SPLIT + PREOPEN}  # fmt: skip
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    te = kept[kept["split"].isin(["validation", "holdout"])].reset_index(drop=True)
    yt = _y(te)
    months = [str(d)[:7] for d in te["session_date"]]
    freq = np.asarray([float((tr["label"] == c).mean()) for c in CLASSES])
    b_freq = brier_rows(np.tile(freq, (len(te), 1)), yt)
    res: dict[str, Any] = {
        "dataset": ds, "securities": secs, "rows": {"train": len(tr), "calibration": len(cal), "test": len(te)},
        "test_from": str(min(te["session_date"])), "test_to": str(max(te["session_date"])),
        "coverage": {c: round(float(kept[f"f_{c}"].notna().mean()), 4) for c in SPLIT + PREOPEN},
        "class_frequency": {"brier": round(float(b_freq.mean()), 5)},
        "models": {},
    }  # fmt: skip
    briers: dict[str, np.ndarray] = {}
    for name, feats in sets.items():
        m = fit_logit(tr, feats, float(mc["C"]), int(mc["max_iter"]), SEED)
        m.calibrator = Calibrator.fit(m.raw_proba(design(cal, feats)), _y(cal), 2**62)  # platt (OQ-98)
        p = m.proba(design(te, feats))
        b = brier_rows(p, yt)
        briers[name] = b
        coef = {f: [round(float(c[feats.index(f)]), 4) for c in m.coef] for f in feats if f not in base}
        res["models"][name] = {"brier": round(float(b.mean()), 5),
                               "hit_rate": round(float(np.mean(p.argmax(axis=1) == yt)), 4),
                               "vs_class_frequency": ci(b - b_freq, months),
                               "coef_out_flat_under": coef}  # fmt: skip
    ref = briers["hz-0.2 (main model inputs)"]
    for name, b in briers.items():
        if b is not ref:
            res["models"][name]["vs_hz02"] = ci(b - ref, months)
    # does the next open gap carry over into the window at all? raw rank correlation, test rows
    t = te[te["f_next_gap_rel"].notna()]
    res["spearman_with_window_rel_pp"] = {
        c: round(float(t[f"f_{c}"].rank().corr(t["relative_pp"].astype(float).rank())), 4)
        for c in SPLIT + PREOPEN
    }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    res = run(a.dataset)
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
