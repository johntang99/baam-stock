"""Move-size model mv-0.1 for the daily horizons (OQ-99, OQ-100). Shadow only.

The relative move y over the window is forecast as scale x multipliers: log(y^2 + c) is regressed (OLS, train split)
on log sigma-h, log 20-day relative and own volatility, log VIX and the earnings inputs (the expected earnings
window of sr.horizon.features.expected_earnings_features, the release-tonight flag, a reaction within 5 sessions);
scale = exp(fitted / 2); the multipliers are quantiles of y / scale on the calibration split. sigma-h-0.1 is left
alone: it still defines the flat threshold (the target); this model only sets the displayed interval.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load

INPUTS = ["log_sigma_hat", "log_rel_vol_20d", "log_own_vol_20d", "log_vix", "earn_exp_in_window", "earn_tonight",
          "earn_within_5s"]  # fmt: skip
NEEDS = ["f_rel_vol_20d", "f_own_vol_20d", "f_vix_level", "f_earn_exp_in_window", "f_earn_tonight",
         "f_earn_sessions_since"]  # fmt: skip


def cfg() -> dict[str, Any]:
    return dict(load("horizon")["move_model"])


def design(f: pd.DataFrame, sigma: pd.Series | np.ndarray) -> np.ndarray:
    """Rows x (1 + INPUTS); NaN where an input is missing (the caller decides; never imputed)."""
    s = np.asarray(sigma, dtype=float)
    floor = float(cfg()["vol_floor_pp"])
    cols = [
        np.log(np.where(s > 0, s, np.nan)),
        np.log(np.maximum(f["f_rel_vol_20d"].astype(float).to_numpy(), floor)),
        np.log(np.maximum(f["f_own_vol_20d"].astype(float).to_numpy(), floor)),
        np.log(f["f_vix_level"].astype(float).to_numpy()),
        f["f_earn_exp_in_window"].astype(float).to_numpy(),
        f["f_earn_tonight"].astype(float).to_numpy(),
        (f["f_earn_sessions_since"].astype(float).to_numpy() <= 5).astype(float),
    ]
    return np.column_stack([np.ones(len(f)), *cols])


def fit(train: pd.DataFrame, calib: pd.DataFrame, quantiles: dict[str, float]) -> dict[str, Any]:
    """The artifact block `move_model` (fitted on train, multipliers on calibration)."""
    c = cfg()
    xt = design(train, train["sigma_hat_pp"])
    y = train["relative_pp"].astype(float).to_numpy()
    ok = np.isfinite(xt).all(axis=1) & np.isfinite(y)
    if ok.sum() < int(c["min_train_rows"]):
        raise ValueError(f"move model: {int(ok.sum())} complete train rows < {c['min_train_rows']}")
    eps = float(np.median(y[ok] ** 2)) * float(c["eps_share"])
    beta = np.linalg.lstsq(xt[ok], np.log(y[ok] ** 2 + eps), rcond=None)[0]
    xc = design(calib, calib["sigma_hat_pp"])
    yc = calib["relative_pp"].astype(float).to_numpy()
    okc = np.isfinite(xc).all(axis=1) & np.isfinite(yc)
    z = yc[okc] / np.exp(xc[okc] @ beta / 2)
    return {
        "version": c["version"],
        "inputs": INPUTS,
        "beta": [round(float(b), 8) for b in beta],
        "eps": round(eps, 8),
        "multipliers": {q: round(float(np.quantile(z, lvl)), 6) for q, lvl in quantiles.items()},
        "n_train": int(ok.sum()),
        "n_calibration": int(okc.sum()),
    }


def scale(mm: dict[str, Any], f: pd.DataFrame, sigma: pd.Series | np.ndarray) -> np.ndarray:
    return np.asarray(np.exp(design(f, sigma) @ np.asarray(mm["beta"], dtype=float) / 2), dtype=float)


def quantiles(
    mm: dict[str, Any], f: pd.DataFrame, sigma: pd.Series | np.ndarray
) -> list[dict[str, float] | None]:
    """Per row {p10, p50, p90} in relative pp, or None when an input is missing."""
    s = scale(mm, f, sigma)
    return [None if not np.isfinite(v) else {q: round(float(m) * float(v), 6) for q, m in mm["multipliers"].items()}
            for v in s]  # fmt: skip


def add_training_inputs(conn: Any, frame: pd.DataFrame, horizon_sessions: int, times: pd.DataFrame,
                        as_of: datetime) -> pd.DataFrame:  # fmt: skip
    """Adds f_vix_level and the expected earnings columns to dataset rows (each from data known by the row's own
    16:30 publish time: vix_features and expected_earnings_features check that)."""
    from sr.horizon.bars import load_bars
    from sr.horizon.features import expected_earnings_features, vix_features

    f = frame.drop(columns=[c for c in ("f_vix_level", "f_vix_chg_5d", "f_earn_exp_in_window", "f_earn_exp_days")
                            if c in frame.columns])  # fmt: skip
    parts = []
    for sec, g in f.groupby("security_id"):
        days = pd.Index(sorted(g["session_date"].unique()))
        e = expected_earnings_features(days, str(sec), times, horizon_sessions)
        e["security_id"], e["session_date"] = sec, e.index
        parts.append(e.reset_index(drop=True))
    if parts:
        f = f.merge(pd.concat(parts), on=["security_id", "session_date"], how="left")
    lo, hi = f["session_date"].min(), f["session_date"].max()
    vix = load_bars(conn, ["sec_vix"], lo - timedelta(days=60), hi + timedelta(days=1), as_of)
    if vix.empty:
        raise ValueError("move model needs sec_vix daily bars (sr horizon vix --backfill)")
    v = vix_features(pd.Index(sorted(f["session_date"].unique())), vix)
    v["session_date"] = v.index
    return f.merge(v.reset_index(drop=True)[["session_date", "f_vix_level"]], on="session_date", how="left")


# ---------------------------------------------------------------- fr-0.1: flat probability from the move model (OQ-114)
def flat_cfg() -> dict[str, Any]:
    return dict(load("horizon")["flat_model"])


def fit_flat(mm: dict[str, Any], calib: pd.DataFrame) -> dict[str, Any]:
    """The artifact block `flat_model`: the calibration-split distribution of |y / scale| as a quantile grid
    (scripts/flat_from_range_pilot.py variant A_emp; the grid replaces the full sorted sample)."""
    c = flat_cfg()
    s = scale(mm, calib, calib["sigma_hat_pp"])
    z = np.abs(calib["relative_pp"].astype(float).to_numpy() / s)
    z = np.sort(z[np.isfinite(z)])
    if len(z) < int(c["min_calibration_rows"]):
        raise ValueError(f"flat model: {len(z)} calibration rows < {c['min_calibration_rows']}")
    probs = np.linspace(0.0, 1.0, int(c["grid_points"]))
    return {
        "version": c["version"],
        "move_model": mm["version"],
        "abs_z_quantiles": [round(float(v), 6) for v in np.quantile(z, probs)],
        "n_calibration": len(z),
    }


def flat_probability(fm: dict[str, Any], band: np.ndarray, scale_: np.ndarray) -> np.ndarray:
    """P(|y| <= band) = P(|z| <= band / scale) from the stored grid (linear between grid points, 0 below its
    first point, 1 above its last). NaN where the scale is missing."""
    grid = np.asarray(fm["abs_z_quantiles"], dtype=float)
    probs = np.linspace(0.0, 1.0, len(grid))
    r = np.asarray(band, dtype=float) / np.asarray(scale_, dtype=float)
    out = np.interp(np.nan_to_num(r, nan=0.0), grid, probs, left=0.0, right=1.0)
    return np.asarray(np.where(np.isfinite(r), out, np.nan), dtype=float)


def with_flat(p: np.ndarray, pf: np.ndarray, floor: float) -> np.ndarray:
    """Replace the flat column of rows of (out, flat, under); outperform / underperform keep their ratio. The
    probability floor and renormalisation are the calibrator's (train.yaml calibration.prob_floor)."""
    p = np.atleast_2d(np.asarray(p, dtype=float))
    pf = np.clip(np.asarray(pf, dtype=float), floor, 1 - 2 * floor)
    side = p[:, 0] + p[:, 2]
    out = np.column_stack([(1 - pf) * p[:, 0] / side, pf, (1 - pf) * p[:, 2] / side])
    out = np.maximum(out, floor)
    return np.asarray(out / out.sum(axis=1, keepdims=True), dtype=float)
