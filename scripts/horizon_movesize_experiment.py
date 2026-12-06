"""Offline experiment (OQ-99): move-size forecasts and the earnings window for the daily horizons. Research only.

Nothing is registered, deployed or published. For each target, on ONE pooled dataset (sr horizon dataset; the
relative return y = relative_pp of every kept row), with the dataset's own splits:

Part A · move size. Forecast the quantiles p10 / p50 / p90 of y and p50 / p80 of |y| (the interval and the
move_quantiles of contract-1.0). Every method is "scale x multipliers": a scale s per row, multipliers = empirical
quantiles of y / s (and |y| / s) on the calibration split.
  static    s = the security's train-split RMS of y (unconditional; the simple baseline)
  live      s = sigma_hat_pp (sigma-h-0.1 EWMA of realised windows; what production uses today)
  vol       s = exp(OLS of log(y^2 + c) on log sigma_hat, log rel_vol_20d, log own_vol_20d, log VIX) / 2
  vol_earn  vol + f_earn_exp_in_window, f_earn_tonight, small-since-earnings (the expected earnings window, OQ-99)
Score: mean pinball loss over the quantiles; paired difference vs `static` and vs `live` on the holdout primary
(non-overlapping) rows with a calendar-month block bootstrap 95 % CI (as horizon-0.1); p10-p90 coverage (target 80 %).

Part B · direction in earnings windows. The pooled Platt direction model (as the shadow models, OQ-98) scored on the
holdout split by f_earn_exp_in_window: Brier minus class_frequency, with CIs.

Part C · how good the expected-earnings flag is: precision / recall against the release actually reacted to inside
the window (known only afterwards; used here for scoring only).

    uv run python scripts/horizon_movesize_experiment.py ds_1d ds_5d ds_20d [--out FILE]
"""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.calendar import get_calendar
from sr.db import connect
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.evidence.filings import calendar_path, event_times_from_calendar
from sr.horizon.bars import load_bars
from sr.horizon.features import expected_earnings_features, names, releases_known, vix_features
from sr.horizon.labels import sessions_of
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

SEED = 20261205
N_BOOT = 2000
QY = {"p10": 0.10, "p50": 0.50, "p90": 0.90}
QA = {"p50": 0.50, "p80": 0.80}


def pinball(y: np.ndarray, q: np.ndarray, tau: float) -> np.ndarray:
    d = y - q
    return np.asarray(np.maximum(tau * d, (tau - 1) * d), dtype=float)


def ci(d: np.ndarray, months: list[str]) -> dict[str, Any]:
    e, lo, hi = index_bootstrap(len(d), months, lambda ix: float(d[ix].mean()), SEED, N_BOOT, 0.95)
    return {"diff": round(e, 4), "ci95": [round(lo, 4), round(hi, 4)],
            "verdict": "better" if hi < 0 else "worse" if lo > 0 else "no difference"}  # fmt: skip


def actual_in_window(f: pd.DataFrame, times: pd.DataFrame, k: int) -> np.ndarray:
    """Scoring only: a release (deduplicated) whose first reacting session (first close after known_at) lies in
    (window_start, window_end]."""
    cal = get_calendar()
    out = np.zeros(len(f), dtype=bool)
    react: dict[str, list[Any]] = {}
    far = pd.Timestamp("2100-01-01", tz="UTC")
    for sec in f["security_id"].unique():
        rel = releases_known(times, sec, far, 20)
        react[sec] = [cal.next_open_session_after(t.to_pydatetime()).session_date for t in rel]
    for i, (sec, a, b) in enumerate(zip(f["security_id"], f["window_start"], f["window_end"], strict=True)):
        out[i] = any(a < r <= b for r in react.get(sec, []))
    return out


def add_inputs(conn: Any, f: pd.DataFrame, times: pd.DataFrame, k: int) -> pd.DataFrame:
    f = f.copy()
    parts = []
    for sec, g in f.groupby("security_id"):
        days = pd.Index(sorted(g["session_date"].unique()))
        e = expected_earnings_features(days, str(sec), times, k)
        e["security_id"], e["session_date"] = sec, e.index
        parts.append(e.reset_index(drop=True))
    f = f.merge(pd.concat(parts), on=["security_id", "session_date"], how="left")
    lo, hi = f["session_date"].min(), f["session_date"].max()
    vix = load_bars(
        conn, ["sec_vix"], lo - timedelta(days=60), hi + timedelta(days=1), pd.Timestamp.now(tz="UTC")
    )
    v = vix_features(pd.Index(sorted(f["session_date"].unique())), vix)
    v["f_vix_level"] = v["f_vix_level"].ffill(limit=3)  # a short VIX gap only (Cboe holidays)
    v["session_date"] = v.index
    f = f.merge(v.reset_index(drop=True), on="session_date", how="left")
    return f


def vol_design(f: pd.DataFrame, earn: bool) -> np.ndarray:
    cols: list[Any] = [np.log(f["sigma_hat_pp"].astype(float)), np.log(f["f_rel_vol_20d"].astype(float).clip(lower=1e-3)),
            np.log(f["f_own_vol_20d"].astype(float).clip(lower=1e-3)), np.log(f["f_vix_level"].astype(float))]  # fmt: skip
    if earn:
        cols += [f["f_earn_exp_in_window"].astype(float), f["f_earn_tonight"].astype(float),
                 (f["f_earn_sessions_since"].astype(float) <= 5).astype(float)]  # fmt: skip
    return np.column_stack([np.ones(len(f)), *[np.asarray(c, dtype=float) for c in cols]])


def scales(tr: pd.DataFrame, parts: dict[str, pd.DataFrame]) -> dict[str, dict[str, np.ndarray]]:
    y = tr["relative_pp"].astype(float).to_numpy()
    rms = tr.groupby("security_id")["relative_pp"].apply(
        lambda s: float(np.sqrt((s.astype(float) ** 2).mean()))
    )
    c = float(np.median(y**2)) * 0.01
    out: dict[str, dict[str, np.ndarray]] = {}
    beta = {e: np.linalg.lstsq(vol_design(tr, e), np.log(y**2 + c), rcond=None)[0] for e in (False, True)}
    for name, p in parts.items():
        out[name] = {
            "static": p["security_id"]
            .map(rms)
            .astype(float)
            .fillna(float(np.sqrt((y**2).mean())))
            .to_numpy(),
            "live": p["sigma_hat_pp"].astype(float).to_numpy(),
            "vol": np.exp(vol_design(p, False) @ beta[False] / 2),
            "vol_earn": np.exp(vol_design(p, True) @ beta[True] / 2),
        }
    out["_beta"] = {"vol_earn": beta[True]}
    return out


def part_a(tr: pd.DataFrame, cal: pd.DataFrame, val: pd.DataFrame, hold: pd.DataFrame) -> dict[str, Any]:
    s = scales(tr, {"cal": cal, "val": val, "hold": hold})
    res: dict[str, Any] = {"vol_earn_coef": dict(zip(
        ["const", "log_sigma", "log_rel_vol20", "log_own_vol20", "log_vix", "earn_exp_in_window", "earn_tonight",
         "earn_within_5s"], [round(float(b), 3) for b in s["_beta"]["vol_earn"]], strict=True))}  # fmt: skip
    yc = cal["relative_pp"].astype(float).to_numpy()
    loss: dict[str, dict[str, np.ndarray]] = {}
    for m in ("static", "live", "vol", "vol_earn"):
        z = yc / s["cal"][m]
        my = {q: float(np.quantile(z, t)) for q, t in QY.items()}
        ma = {q: float(np.quantile(np.abs(z), t)) for q, t in QA.items()}
        for split, p in (("val", val), ("hold", hold)):
            y = p["relative_pp"].astype(float).to_numpy()
            sc = s[split][m]
            ly = np.mean([pinball(y, my[q] * sc, t) for q, t in QY.items()], axis=0)
            la = np.mean([pinball(np.abs(y), ma[q] * sc, t) for q, t in QA.items()], axis=0)
            loss.setdefault(split, {})[m] = ly
            loss.setdefault(split + "_abs", {})[m] = la
            if split == "hold":
                cov = float(((y >= my["p10"] * sc) & (y <= my["p90"] * sc)).mean())
                res.setdefault("methods", {})[m] = {"interval_loss": round(float(ly.mean()), 4),
                                                    "abs_move_loss": round(float(la.mean()), 4),
                                                    "coverage_p10_p90": round(cov, 3)}  # fmt: skip
    months = [str(d)[:7] for d in hold["session_date"]]
    ew = hold["f_earn_exp_in_window"].astype(bool).to_numpy()
    for m in ("live", "vol", "vol_earn"):
        r = res["methods"][m]
        r["interval_vs_static"] = ci(loss["hold"][m] - loss["hold"]["static"], months)
        r["interval_vs_live"] = ci(loss["hold"][m] - loss["hold"]["live"], months)
        r["abs_vs_static"] = ci(loss["hold_abs"][m] - loss["hold_abs"]["static"], months)
        r["abs_vs_live"] = ci(loss["hold_abs"][m] - loss["hold_abs"]["live"], months)
        r["skill_vs_static_pct"] = round(
            100 * (1 - loss["hold"][m].mean() / loss["hold"]["static"].mean()), 2
        )
        r["skill_vs_live_pct"] = round(100 * (1 - loss["hold"][m].mean() / loss["hold"]["live"].mean()), 2)
        r["val_interval_vs_live"] = round(float((loss["val"][m] - loss["val"]["live"]).mean()), 4)
        if ew.sum() >= 10:
            r["earn_window_rows_vs_live"] = ci(loss["hold"][m][ew] - loss["hold"]["live"][ew],
                                               [months[i] for i in np.flatnonzero(ew)])  # fmt: skip
    return res


def part_b(tr: pd.DataFrame, cal: pd.DataFrame, hold: pd.DataFrame) -> dict[str, Any]:
    feats = names("hz-0.2")
    model = fit_logit(tr, feats, 0.5, 2000, SEED)
    calib = Calibrator.fit(model.raw_proba(design(cal, feats)), cal["label"].map({c: i for i, c in enumerate(CLASSES)})
                           .to_numpy(dtype=int), 10**9, 0.01)  # fmt: skip
    p = calib.transform(model.raw_proba(design(hold, feats)))
    y = hold["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)
    freq = np.asarray([float((tr["label"] == c).mean()) for c in CLASSES])
    oh = np.eye(3)[y]
    d = ((p - oh) ** 2).sum(axis=1) - ((freq - oh) ** 2).sum(axis=1)
    months = [str(x)[:7] for x in hold["session_date"]]
    ew = hold["f_earn_exp_in_window"].astype(bool).to_numpy()
    out: dict[str, Any] = {}
    for g, m in (("all", np.ones(len(y), bool)), ("earnings_window", ew), ("other", ~ew)):
        if m.sum() >= 10:
            out[g] = {"n": int(m.sum()), "hit_rate": round(float((p[m].argmax(1) == y[m]).mean()), 4)} | ci(
                d[m], [months[i] for i in np.flatnonzero(m)])  # fmt: skip
    return out


def part_d(tr: pd.DataFrame, hold: pd.DataFrame) -> dict[str, Any]:
    """Large relative move: P(|y| > m x sigma_hat) by a logistic regression on the move-model inputs, against the
    train-split frequency (Brier, BSS, month-block CI on the paired difference)."""
    from sklearn.linear_model import LogisticRegression

    out: dict[str, Any] = {}
    for m in (1.5, 2.0):
        yt = (tr["relative_pp"].astype(float).abs() > m * tr["sigma_hat_pp"].astype(float)).to_numpy(
            dtype=int
        )
        yh = (hold["relative_pp"].astype(float).abs() > m * hold["sigma_hat_pp"].astype(float)).to_numpy(
            dtype=int
        )
        xt, xh = vol_design(tr, True)[:, 1:], vol_design(hold, True)[:, 1:]
        ok = np.isfinite(xt).all(axis=1)
        clf = LogisticRegression(C=1.0, max_iter=2000).fit(xt[ok], yt[ok])
        p = clf.predict_proba(xh)[:, 1]
        base = float(yt[ok].mean())
        d = (p - yh) ** 2 - (base - yh) ** 2
        months = [str(x)[:7] for x in hold["session_date"]]
        ew = hold["f_earn_exp_in_window"].astype(bool).to_numpy()
        out[f"m{m}"] = {"base_rate_train": round(base, 4), "rate_holdout": round(float(yh.mean()), 4),
                        "brier": round(float(((p - yh) ** 2).mean()), 5), "brier_base": round(float(((base - yh) ** 2).mean()), 5),
                        "bss": round(float(1 - ((p - yh) ** 2).sum() / ((base - yh) ** 2).sum()), 4),
                        "rate_in_earn_window": round(float(yh[ew].mean()), 4) if ew.any() else None,
                        "mean_p_in_earn_window": round(float(p[ew].mean()), 4) if ew.any() else None,
                        "coef": [round(float(c), 3) for c in clf.coef_[0]]} | ci(d, months)  # fmt: skip
    return out


def run(conn: Any, ds: str, times: pd.DataFrame) -> dict[str, Any]:
    row, frame = load_dataset(conn, ds)
    target = str(row["target_id"])
    k = sessions_of(target)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
    kept = add_inputs(conn, kept, times, k)
    kept = kept[kept["f_vix_level"].notna() & (kept["sigma_hat_pp"].astype(float) > 0)].reset_index(drop=True)
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    val = kept[(kept["split"] == "validation") & kept["primary"].astype(bool)].reset_index(drop=True)
    hold = kept[(kept["split"] == "holdout") & kept["primary"].astype(bool)].reset_index(drop=True)
    hold_all = kept[kept["split"] == "holdout"].reset_index(drop=True)
    flag = hold_all["f_earn_exp_in_window"].astype(bool).to_numpy()
    act = actual_in_window(hold_all, times, k)
    out: dict[str, Any] = {
        "dataset": ds, "target": target, "securities": sorted(kept["security_id"].unique()),
        "rows": {"train": len(tr), "calibration": len(cal), "validation": len(val), "holdout": len(hold)},
        "earnings_flag_holdout_all": {"share_flagged": round(float(flag.mean()), 3),
                                      "share_actual": round(float(act.mean()), 3),
                                      "precision": round(float(act[flag].mean()), 3) if flag.any() else None,
                                      "recall": round(float(flag[act].mean()), 3) if act.any() else None},
        "move_size": part_a(tr, cal, val, hold),
        "direction_by_earnings_window": part_b(tr, cal, hold),
        "large_move": part_d(tr, hold),
    }  # fmt: skip
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    times = event_times_from_calendar(pd.read_parquet(calendar_path()))
    with connect() as conn:
        res = [run(conn, d, times) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
