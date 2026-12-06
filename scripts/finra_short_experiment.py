"""Offline experiment (OQ-102): FINRA daily short volume as an input to the daily horizons. Research only.

Inputs: sr.horizon.features.short_volume_features (5-session short ratio and its z-score vs the previous 60, from
files available by the 16:30 forecast) on the pooled datasets. Rows without the inputs are dropped from BOTH variants,
so each comparison is on identical rows.
  direction  pooled hz-0.2 logit + Platt (the OQ-98 shadow setup) with and without the two inputs: holdout Brier,
             paired difference (with - without) and vs class_frequency, month-block CI
  move size  the mv-0.1 log-variance regression with and without short_ratio_z: holdout pinball (p10/p50/p90)

    uv run python scripts/finra_short_experiment.py ds_1d ds_5d ds_20d [--out FILE]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.db import connect
from sr.eval.metrics import CLASSES
from sr.evidence.filings import calendar_path, event_times_from_calendar
from sr.horizon.features import names, short_volume_features
from sr.horizon.labels import sessions_of
from sr.marketdata.providers.finra import load_cache
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

SEED = 20261205
SHORT = ["short_ratio_5d", "short_ratio_z"]


def _ms() -> Any:
    p = Path(__file__).with_name("horizon_movesize_experiment.py")
    spec = importlib.util.spec_from_file_location("movesize", p)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def add_short(f: pd.DataFrame, finra: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for sec, g in f.groupby("security_id"):
        days = pd.Index(sorted(g["session_date"].unique()))
        s = short_volume_features(days, str(sec).removeprefix("sec_").upper(), finra)
        s["security_id"], s["session_date"] = sec, s.index
        parts.append(s.reset_index(drop=True))
    return f.merge(pd.concat(parts), on=["security_id", "session_date"], how="left")


def direction(tr: pd.DataFrame, cal: pd.DataFrame, hold: pd.DataFrame, ms: Any) -> dict[str, Any]:
    y = hold["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)
    oh = np.eye(3)[y]
    freq = np.asarray([float((tr["label"] == c).mean()) for c in CLASSES])
    b: dict[str, np.ndarray] = {}
    for name, feats in (("without", names("hz-0.2")), ("with", [*names("hz-0.2"), *SHORT])):
        model = fit_logit(tr, feats, 0.5, 2000, SEED)
        yc = cal["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)
        calib = Calibrator.fit(model.raw_proba(design(cal, feats)), yc, 10**9, 0.01)
        p = calib.transform(model.raw_proba(design(hold, feats)))
        b[name] = ((p - oh) ** 2).sum(axis=1)
    base = ((freq - oh) ** 2).sum(axis=1)
    months = [str(d)[:7] for d in hold["session_date"]]
    return {"brier_without": round(float(b["without"].mean()), 4), "brier_with": round(float(b["with"].mean()), 4),
            "brier_class_freq": round(float(base.mean()), 4),
            "with_vs_without": ms.ci(b["with"] - b["without"], months),
            "with_vs_class_freq": ms.ci(b["with"] - base, months)}  # fmt: skip


def move(tr: pd.DataFrame, cal: pd.DataFrame, hold: pd.DataFrame, ms: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    losses = {}
    for name, extra in (("without", False), ("with", True)):

        def X(f: pd.DataFrame, extra: bool = extra) -> np.ndarray:
            x = ms.vol_design(f, True)
            return np.column_stack([x, f["f_short_ratio_z"].astype(float).to_numpy()]) if extra else x

        y = tr["relative_pp"].astype(float).to_numpy()
        c = float(np.median(y**2)) * 0.01
        beta = np.linalg.lstsq(X(tr), np.log(y**2 + c), rcond=None)[0]
        yc = cal["relative_pp"].astype(float).to_numpy()
        z = yc / np.exp(X(cal) @ beta / 2)
        mult = {q: float(np.quantile(z, t)) for q, t in ms.QY.items()}
        yh = hold["relative_pp"].astype(float).to_numpy()
        s = np.exp(X(hold) @ beta / 2)
        losses[name] = np.mean([ms.pinball(yh, mult[q] * s, t) for q, t in ms.QY.items()], axis=0)
        out[f"pinball_{name}"] = round(float(losses[name].mean()), 4)
        if extra:
            out["short_z_coef"] = round(float(beta[-1]), 4)
    out["with_vs_without"] = ms.ci(
        losses["with"] - losses["without"], [str(d)[:7] for d in hold["session_date"]]
    )
    return out


def run(conn: Any, ds: str, finra: pd.DataFrame, ms: Any) -> dict[str, Any]:
    row, frame = load_dataset(conn, ds)
    k = sessions_of(str(row["target_id"]))
    kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
    kept = ms.add_inputs(conn, kept, event_times_from_calendar(pd.read_parquet(calendar_path())), k)
    kept = add_short(kept, finra)
    need = ["f_short_ratio_5d", "f_short_ratio_z", "f_vix_level"]
    kept = kept[kept[need].notna().all(axis=1) & (kept["sigma_hat_pp"].astype(float) > 0)].reset_index(
        drop=True
    )
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    hold = kept[(kept["split"] == "holdout") & kept["primary"].astype(bool)].reset_index(drop=True)
    return {"dataset": ds, "target": row["target_id"], "rows": {"train": len(tr), "calibration": len(cal), "holdout": len(hold)},
            "direction": direction(tr, cal, hold, ms), "move_size": move(tr, cal, hold, ms)}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    finra = load_cache(datetime.now(UTC))
    if finra.empty:
        raise SystemExit("no FINRA cache: run sr finra sync first")
    ms = _ms()
    with connect() as conn:
        res = [run(conn, d, finra, ms) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
