"""News as a direction input for the daily forecasts (OQ-112; research only, no LLM calls).

Alpaca's free news (fiscal.ai) starts 2026-04-29, so only ~7 months exist: a first look, not a gate (the 2-year
holdout rule cannot be met). Items are the OQ-103 cache (data/news/alpaca_items.parquet: id, created_at, symbols).
Per security and origin session D, known by the 16:30 forecast: news_1d = items tagged with the ticker in
(previous session 16:30, D 16:30] ET, has_news = news_1d > 0, news_z = log1p(news_1d) minus its previous 20-session
mean. Two ideas are tested:

  attention - does a busy news day tilt the next window (news_z, has_news)?
  news vs quiet moves - the finance literature finds that moves with news tend to continue and moves without news
            tend to reverse; inputs: the day's relative move (hz-0.2 rel_mom_1d) split by has_news.

The main model's inputs (hz-0.2) are fitted on the dataset's train split (2016-2023) with Platt calibration on its
calibration split, exactly as in production. Rows inside the news history (all in the holdout) get its
probabilities; a second-stage logit on [log p_out/p_flat, log p_under/p_flat] with or without the news inputs is
fitted on the first half of those sessions and scored on the second (paired Brier difference, session-block 95 % CI;
5d uses non-overlapping windows). Read-only: nothing is written to any database.

    DIRECT_URL=postgresql://postgres@127.0.0.1:55432/realdata uv run python scripts/news_direction_pilot.py ds_1d ds_5d
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load, repo_root
from sr.db import connect
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.horizon.features import names, publish_at
from sr.horizon.labels import sessions_of
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit, load_dataset

SEED = 20261209
N_BOOT = 2000
START = pd.Timestamp("2026-04-29").date()
CACHE = repo_root() / "data" / "news" / "alpaca_items.parquet"
BASE2 = ["base_lo", "base_lu"]
ATTN = ["news_z", "has_news"]
SPLITMOVE = ["mom_news", "mom_quiet"]


def news_counts(items: pd.DataFrame, secs: list[str], sessions: list[Any]) -> pd.DataFrame:
    pub = [pd.Timestamp(publish_at(d)).value for d in sessions]
    out = []
    tags = items["symbols"].str.split(",")
    for sec in secs:
        tk = sec.removeprefix("sec_").upper()
        ts = np.sort(items.loc[tags.apply(lambda s, tk=tk: tk in s), "created_at"].dt.as_unit("ns")
                     .astype("int64").to_numpy())  # fmt: skip
        for i, d in enumerate(sessions):
            lo = pub[i - 1] if i else pub[i] - 86_400 * 10**9
            n = int(np.searchsorted(ts, pub[i], side="right") - np.searchsorted(ts, lo, side="right"))
            out.append({"security_id": sec, "session_date": d, "news_1d": n})
    f = pd.DataFrame(out).sort_values(["security_id", "session_date"])
    lg = np.log1p(f["news_1d"])
    f["f_news_z"] = lg - lg.groupby(f["security_id"]).transform(
        lambda s: s.shift(1).rolling(20, min_periods=10).mean()
    )
    f["f_has_news"] = (f["news_1d"] > 0).astype(float)
    return f


def _y(f: pd.DataFrame) -> np.ndarray:
    return f["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)


def brier_rows(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.asarray(((p - np.eye(3)[y]) ** 2).sum(axis=1), dtype=float)


def ci(d: np.ndarray, groups: list[str]) -> dict[str, Any]:
    e, lo, hi = index_bootstrap(len(d), groups, lambda ix: float(d[ix].mean()), SEED, N_BOOT, 0.95)
    return {"diff": round(e, 5), "ci95": [round(lo, 5), round(hi, 5)],
            "verdict": "better" if hi < 0 else "worse" if lo > 0 else "no difference"}  # fmt: skip


def spearman_ci(x: np.ndarray, y: np.ndarray, groups: list[str]) -> dict[str, Any]:
    rx, ry = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()

    def rho(ix: np.ndarray) -> float:
        return float(np.corrcoef(rx[ix], ry[ix])[0, 1])

    e, lo, hi = index_bootstrap(len(x), groups, rho, SEED, N_BOOT, 0.95)
    return {"n": len(x), "rho": round(e, 4), "ci95": [round(lo, 4), round(hi, 4)]}


def run(conn: Any, ds: str, items: pd.DataFrame) -> dict[str, Any]:
    mc = load("horizon")["model"]
    row, frame = load_dataset(conn, ds)
    target = str(row["target_id"])
    k = sessions_of(target)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna() & frame["label"].notna()]
    kept = kept[kept["sigma_hat_pp"].astype(float) > 0].reset_index(drop=True)
    base = names("hz-0.2")
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    m = fit_logit(tr, base, float(mc["C"]), int(mc["max_iter"]), SEED)
    m.calibrator = Calibrator.fit(m.raw_proba(design(cal, base)), _y(cal), 2**62)  # platt (OQ-98)

    w = kept[kept["session_date"] >= START].reset_index(drop=True)
    sess = sorted(w["session_date"].unique())
    w = w.merge(
        news_counts(items, sorted(w["security_id"].unique()), sess), on=["security_id", "session_date"]
    )
    w = w[w["f_news_z"].notna() & w["f_rel_mom_1d"].notna()].reset_index(drop=True)
    p = np.clip(m.proba(design(w, base)), 1e-6, 1.0)
    w["f_base_lo"], w["f_base_lu"] = np.log(p[:, 0] / p[:, 1]), np.log(p[:, 2] / p[:, 1])
    mom = w["f_rel_mom_1d"].astype(float)
    w["f_mom_news"], w["f_mom_quiet"] = mom * w["f_has_news"], mom * (1 - w["f_has_news"])
    for i, c in enumerate(CLASSES):
        w[f"p_{c}"] = p[:, i]

    # descriptive, all rows in the news history: does the day's relative move continue (rho > 0) or reverse?
    days = [str(d) for d in w["session_date"]]
    y_pp = w["relative_pp"].astype(float).to_numpy()
    nz = w["f_has_news"].to_numpy() > 0
    desc = {
        "news_rows_share": round(float(nz.mean()), 3),
        "items_per_row_mean": round(float(w["news_1d"].mean()), 2),
        "day_move_vs_window_with_news": spearman_ci(mom[nz].to_numpy(), y_pp[nz], [d for d, z in zip(days, nz, strict=True) if z]),
        "day_move_vs_window_quiet": spearman_ci(mom[~nz].to_numpy(), y_pp[~nz], [d for d, z in zip(days, nz, strict=True) if not z]),
        "news_z_vs_window": spearman_ci(w["f_news_z"].to_numpy(), y_pp, days),
    }  # fmt: skip

    if k > 1:  # non-overlapping windows for the fit / score part
        order = {d: i for i, d in enumerate(sorted(w["session_date"].unique()))}
        w = w[[order[d] % k == 0 for d in w["session_date"]]].reset_index(drop=True)
    u = sorted(w["session_date"].unique())
    mid = u[len(u) // 2]
    fit, te = w[w["session_date"] < mid], w[w["session_date"] >= mid].reset_index(drop=True)
    yt = _y(te)
    groups = [str(d) for d in te["session_date"]]
    freq = np.asarray([float((fit["label"] == c).mean()) for c in CLASSES])
    b_freq = brier_rows(np.tile(freq, (len(te), 1)), yt)
    b_main = brier_rows(te[[f"p_{c}" for c in CLASSES]].to_numpy(), yt)
    res: dict[str, Any] = {
        "dataset": ds, "target": target, "window_rows": len(w), "rows_fit": len(fit), "rows_test": len(te),
        "fit": [str(u[0]), str(u[len(u) // 2 - 1])], "test": [str(mid), str(u[-1])],
        "descriptive": desc,
        "brier": {"class_frequency (first half)": round(float(b_freq.mean()), 5),
                  "main model inputs, as trained (hz-0.2)": round(float(b_main.mean()), 5)},
        "vs_refit_main": {},
    }  # fmt: skip
    sets = {"refit main": BASE2, "+ attention": BASE2 + ATTN, "+ news vs quiet move": BASE2 + SPLITMOVE,
            "+ both": BASE2 + ATTN + SPLITMOVE}  # fmt: skip
    briers = {}
    for name, feats in sets.items():
        s = fit_logit(fit, feats, float(mc["C"]), int(mc["max_iter"]), SEED)
        b = brier_rows(s.proba(design(te, feats)), yt)
        briers[name] = b
        res["brier"][name] = round(float(b.mean()), 5)
        if name != "refit main":
            res["vs_refit_main"][name] = ci(b - briers["refit main"], groups) | {
                "coef_out_flat_under": {f: [round(float(c[feats.index(f)]), 3) for c in s.coef]
                                        for f in feats if f not in BASE2}}  # fmt: skip
    res["refit_main_vs_class_frequency"] = ci(briers["refit main"] - b_freq, groups)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if not CACHE.exists():
        raise SystemExit(f"{CACHE} missing: run scripts/news_attention_experiment.py --refresh first")
    items = pd.read_parquet(CACHE)
    with connect() as conn:
        res = [run(conn, d, items) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + "\n")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
