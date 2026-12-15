"""Does the closing curve predict the next open? A test of a claim heard from a trader (research only, free data).

Claim: from the shape of the last minutes before today's close, one can tell whether tomorrow opens up or down vs
today's close ("compare today's closing curve with history").

PRE-REGISTERED (written before any result was looked at; nothing below was changed after the first run):
  Data      local Databento cache only: minute quotes data/databento/cache/quotes_1m/<date>.parquet (mid at each
            minute END, split-adjusted) and official opens / closes data/databento/cache/closes.parquet (raw prices;
            split-adjusted here with config/marketdata.yaml splits). 2018-05-01 -> 2026-11-25, i.e. all before the
            23/5 overnight session (2026-12-07), so "open" = the official opening cross after a normal overnight gap.
  Universe  targets: every covered stock (13: ADI AMAT AMD AVGO INTC KLAC LRCX MRVL MU NVDA QCOM TSM TXN); ETFs QQQ, SMH, SOXX, SPY are references only (they also enter the
            chance-selection count, as a trader could pick any ticker).
  Targets   per stock and session D (next session D+1):
              gap    sign of open(D+1) / close(D) - 1 (official prints)
              early  sign of mid(D+1, 09:50 ET) / mid(D, 16:00 ET) - 1 (first 20 minutes included)
            exactly-zero moves are dropped; split ex-dates (D+1 = ex_date) are dropped.
  Features  known at 16:00 D: mid returns over the last 5, 10, 15, 30, 60 min; last-30-min shape: OLS slope and
            quadratic curvature of log mid (in units of the 15:00-16:00 one-minute volatility), close vs the 30-min mean
            mid, position (0..1) of the 30-min max and min; the full-day return close(D)/open(D) - 1; last-5-min return
            minus QQQ's; official close vs the 16:00 mid (closing-cross pressure).
  Methods   (1) rules: mom5 (same sign as last-5-min), rev5 (opposite), mom30, rev30;
            (2) curve matching: k-NN (k = 50, pooled over stocks) on the 31-point last-30-min log-mid curve, each
                curve divided by its own one-minute volatility; neighbours from the training period only; majority
                vote of the neighbours' next-day signs;
            (3) logistic regression (sklearn, C = 1, standardised features, pooled).
  Split     train 2018-05-01 -> 2023-12-29, test 2024-01-02 -> end, touched once.
  Baseline  always predict the training-period majority sign (pooled), per target.
  Stats     hit rate per method vs baseline, paired difference with a session-block bootstrap 95 % CI (2,000 draws,
            seed 7), pooled and per stock.
  Selection the "several stocks are very accurate" effect: over all 17 symbols x 4 rules, rolling 63-session windows
            (step 21) in the test period; count windows with hit rate > 60 %, and the same count for random coin-flip
            predictions (seed 7) as the no-skill reference.

Read-only: no database, no network. Output: data/research/close_curve_gap.json.

    uv run python scripts/close_curve_gap_pilot.py [--out data/research/close_curve_gap.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/databento/cache"
ETFS = {"QQQ", "SMH", "SOXX", "SPY"}
NY = "America/New_York"
TRAIN_END = date(2023, 12, 29)
RULES = ["mom5", "rev5", "mom30", "rev30"]
FEATS = ["r5", "r10", "r15", "r30", "r60", "slope", "curv", "c_vs_mean", "pos_max", "pos_min", "day_ret", "rel5",
         "cross_vs_mid"]  # fmt: skip
SEED = 7


def splits() -> pd.DataFrame:
    cfg = yaml.safe_load((ROOT / "config/marketdata.yaml").read_text())
    rows: list[dict[str, Any]] = cfg.get("splits") or next(
        (v["splits"] for v in cfg.values() if isinstance(v, dict) and "splits" in v), []
    )
    return pd.DataFrame(
        [
            {"symbol": s["symbol"], "ex_date": pd.Timestamp(s["ex_date"]).date(), "ratio": float(s["ratio"])}
            for s in rows
        ]
    )


def adj_factor(sp: pd.DataFrame, symbol: str, d: date) -> float:
    """Raw price / factor = split-adjusted price (splits with ex_date after d)."""
    s = sp[(sp.symbol == symbol) & (sp.ex_date > d)]
    return float(np.prod(s["ratio"].to_numpy(dtype=float))) if len(s) else 1.0


def day_minutes(path: Path) -> pd.DataFrame:
    q = pd.read_parquet(path, columns=["ts", "symbol", "bid", "ask"])
    t = q["ts"].dt.tz_convert(NY)
    hm = t.dt.hour * 60 + t.dt.minute
    keep = ((hm >= 14 * 60 + 59) & (hm <= 16 * 60)) | ((hm >= 9 * 60 + 30) & (hm <= 9 * 60 + 50))
    q = q[keep & (q.bid > 0) & (q.ask >= q.bid)].copy()
    q["mid"] = (q.bid + q.ask) / 2
    q["hm"] = hm[q.index]
    out: pd.DataFrame = q[["symbol", "hm", "mid"]]
    return out


def close_features(m: pd.Series) -> dict[str, Any] | None:
    """m: mid indexed by minute-of-day (14:59 .. 16:00)."""
    need = [16 * 60 - k for k in (0, 5, 10, 15, 30, 60, 61)]
    if any(k not in m.index for k in need):
        return None
    lm = np.log(m.sort_index())
    end = lm[16 * 60]
    vol = float(np.diff(lm.loc[15 * 60 - 1 :].to_numpy()).std()) or 1e-6
    curve = lm.loc[15 * 60 + 30 :]
    if len(curve) < 25:
        return None
    x = (curve.index.to_numpy() - 15 * 60 - 30) / 30.0
    y = (curve.to_numpy() - end) / vol
    p2 = np.polyfit(x, y, 2)
    p1 = np.polyfit(x, y, 1)
    arr = curve.to_numpy()
    full = pd.Series(lm).reindex(range(15 * 60 + 30, 16 * 60 + 1)).interpolate(limit_direction="both")
    return {
        "r5": end - lm[16 * 60 - 5], "r10": end - lm[16 * 60 - 10], "r15": end - lm[16 * 60 - 15],
        "r30": end - lm[16 * 60 - 30], "r60": end - lm[16 * 60 - 60],
        "slope": p1[0], "curv": p2[0], "c_vs_mean": (end - arr.mean()) / vol,
        "pos_max": float(np.argmax(arr)) / (len(arr) - 1), "pos_min": float(np.argmin(arr)) / (len(arr) - 1),
        "curve": ((full.to_numpy() - end) / vol).tolist(), "mid_close": float(np.exp(end)),
    }  # fmt: skip


def build(limit: int | None) -> pd.DataFrame:
    sp = splits()
    closes = pd.read_parquet(CACHE / "closes.parquet", columns=["symbol", "session_date", "open", "close"])
    closes["session_date"] = pd.to_datetime(closes["session_date"]).dt.date
    official: dict[tuple[str, date], tuple[float, float]] = {
        (str(s), d): (float(o), float(c))
        for s, d, o, c in zip(closes.symbol, closes.session_date, closes.open, closes.close, strict=True)
    }
    files = sorted((CACHE / "quotes_1m").glob("*.parquet"))[: limit or None]
    rows: list[dict[str, Any]] = []
    prev: dict[str, dict[str, Any]] = {}
    prev_day: date | None = None
    for f in files:
        d = date.fromisoformat(f.stem)
        q = day_minutes(f)
        # morning of d closes the rows opened on prev_day
        morning = q[q.hm == 9 * 60 + 50].set_index("symbol")["mid"]
        if prev_day is not None:
            for sym, r in prev.items():
                o = official.get((sym, d))
                if o is None or sym not in morning.index:
                    continue
                if ((sp.symbol == sym) & (sp.ex_date == d)).any():
                    continue
                r = dict(r)
                r["gap"] = o[0] / r["close_raw"] - 1
                r["early"] = float(morning[sym]) / r["mid_close"] - 1
                rows.append(r)
        prev, prev_day = {}, d
        aft = q[q.hm >= 14 * 60 + 59]
        feats: dict[str, dict[str, Any]] = {}
        for gsym, g in aft.groupby("symbol"):
            sym = str(gsym)
            fe = close_features(g.groupby("hm")["mid"].last())
            o = official.get((str(sym), d))
            if fe is None or o is None:
                continue
            fac = adj_factor(sp, str(sym), d)
            fe.update(symbol=str(sym), date=d, close_raw=o[1], day_ret=o[1] / o[0] - 1,
                      cross_vs_mid=(o[1] / fac) / fe["mid_close"] - 1)  # fmt: skip
            feats[str(sym)] = fe
        qqq = feats.get("QQQ", {}).get("r5")
        for sym, fe in feats.items():
            fe["rel5"] = fe["r5"] - qqq if qqq is not None else np.nan
            prev[sym] = fe
    df = pd.DataFrame(rows)
    return df


def boot(day: np.ndarray, diff: np.ndarray, n: int = 2000) -> list[float]:
    rng = np.random.default_rng(SEED)
    days, inv = np.unique(day, return_inverse=True)
    s = np.bincount(inv, weights=diff)
    c = np.bincount(inv)
    k = len(days)
    draws = rng.integers(0, k, size=(n, k))
    est = s[draws].sum(1) / c[draws].sum(1)
    return [float(np.quantile(est, 0.025)), float(np.quantile(est, 0.975))]


def score(sub: pd.DataFrame, pred_col: str, base: int) -> dict[str, Any]:
    y = sub["y"].to_numpy()
    hit = (sub[pred_col].to_numpy() == y).astype(float)
    bhit = (y == base).astype(float)
    return {
        "n": int(len(sub)), "hit": round(float(hit.mean()), 4), "baseline_hit": round(float(bhit.mean()), 4),
        "diff": round(float(hit.mean() - bhit.mean()), 4),
        "ci95": [round(v, 4) for v in boot(sub["date"].astype(str).to_numpy(), hit - bhit)],
    }  # fmt: skip


def run_target(df: pd.DataFrame, target: str) -> dict[str, Any]:
    d = df[df[target] != 0].copy()
    d["y"] = (d[target] > 0).astype(int)
    tr = d[(d.date <= TRAIN_END) & ~d.symbol.isin(ETFS)]
    te_all = d[d.date > TRAIN_END].copy()
    base = int(tr["y"].mean() >= 0.5)
    te_all["mom5"] = (te_all.r5 > 0).astype(int)
    te_all["rev5"] = 1 - te_all["mom5"]
    te_all["mom30"] = (te_all.r30 > 0).astype(int)
    te_all["rev30"] = 1 - te_all["mom30"]
    # k-NN curve matching (train neighbours only)
    xtr = np.vstack(list(tr["curve"]))
    nn = NearestNeighbors(n_neighbors=50).fit(xtr)
    _, idx = nn.kneighbors(np.vstack(list(te_all["curve"])))
    te_all["knn"] = (tr["y"].to_numpy()[idx].mean(1) >= 0.5).astype(int)
    # logistic regression
    feats = [f for f in FEATS if tr[f].notna().all()]
    sc = StandardScaler().fit(tr[feats])
    lr = LogisticRegression(C=1.0, max_iter=1000).fit(sc.transform(tr[feats]), tr["y"])
    te_all["logit"] = lr.predict(sc.transform(te_all[feats].fillna(0)))
    te = te_all[~te_all.symbol.isin(ETFS)]
    methods = [*RULES, "knn", "logit"]
    out: dict[str, Any] = {
        "base_rate_up_train": round(float(tr["y"].mean()), 4),
        "base_rate_up_test": round(float(te["y"].mean()), 4),
        "baseline_predicts": "up" if base else "down",
        "n_train": int(len(tr)), "n_test": int(len(te)),
        "logit_coef": dict(zip(feats, [round(float(c), 4) for c in lr.coef_[0]], strict=True)),
        "pooled": {m: score(te, m, base) for m in methods},
        "per_stock": {
            s: {m: score(g, m, base) for m in methods} for s, g in te.groupby("symbol")
        },
    }  # fmt: skip
    # chance selection: rolling 63-session windows, all symbols incl. ETFs, the 4 rules vs coin flips
    rng = np.random.default_rng(SEED)
    te_all["coin"] = rng.integers(0, 2, len(te_all))
    sessions = sorted(te_all.date.unique())
    wins = [sessions[i : i + 63] for i in range(0, len(sessions) - 62, 21)]
    cnt = {"rules": [0, 0], "coin": [0, 0]}
    best = 0.0
    for _sym, g in te_all.groupby("symbol"):
        for w in wins:
            gw = g[g.date.isin(w)]
            if len(gw) < 50:
                continue
            for r in RULES:
                h = float((gw[r] == gw.y).mean())
                cnt["rules"][1] += 1
                cnt["rules"][0] += h > 0.60
                best = max(best, h)
            hc = float((gw["coin"] == gw.y).mean())
            cnt["coin"][1] += 1
            cnt["coin"][0] += hc > 0.60
    out["chance_selection"] = {
        "windows_63_sessions": len(wins), "symbols": int(te_all.symbol.nunique()),
        "rule_windows_over_60pct": f"{cnt['rules'][0]}/{cnt['rules'][1]}",
        "coin_windows_over_60pct": f"{cnt['coin'][0]}/{cnt['coin'][1]}",
        "best_rule_window_hit": round(best, 4),
    }  # fmt: skip
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/research/close_curve_gap.json")
    ap.add_argument("--limit", type=int, default=None, help="first N day files only (smoke test)")
    a = ap.parse_args()
    df = build(a.limit)
    res: dict[str, Any] = {
        "preregistered": "see script docstring", "rows": int(len(df)),
        "sessions": [str(df.date.min()), str(df.date.max())],
        "gap": run_target(df, "gap"), "early": run_target(df, "early"),
    }  # fmt: skip
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("rows", "sessions")}))
    for t in ("gap", "early"):
        r = res[t]
        print(
            t,
            "base up train/test",
            r["base_rate_up_train"],
            r["base_rate_up_test"],
            "baseline",
            r["baseline_predicts"],
        )
        for m, s in r["pooled"].items():
            print(f"  {m:6} hit {s['hit']:.3f} vs {s['baseline_hit']:.3f} diff {s['diff']:+.3f} {s['ci95']}")
        print("  chance", r["chance_selection"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
