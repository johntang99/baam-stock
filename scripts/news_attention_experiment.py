"""Exploratory (OQ-103): does news activity help the move-size model? Research only; nothing registered.

Alpaca's free news API keeps history from 2026-04-29 only (~7 months), far short of the 2-year holdout rule, so this
is a first look, not a gate. Items for the forecast tickers are cached to data/news/alpaca_items.parquet (id,
created_at, symbols; no text). Per security and origin session D: news_1d = items tagged with the ticker created in
(previous session 16:30, D 16:30] ET (known by the 16:30 forecast), news_z = log1p(news_1d) minus its mean over the
previous 20 sessions. On the pooled close_1d / close_5d datasets, rows inside the news history: the log-variance
move regression (scripts/horizon_movesize_experiment.py vol_design with earnings) with and without news_z, fitted on
the first half of the sessions and scored (mean pinball of p10/p50/p90 with the same multiplier rule) on the second.

    uv run python scripts/news_attention_experiment.py ds_1d ds_5d [--refresh] [--out FILE]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import repo_root
from sr.db import connect
from sr.evidence.filings import calendar_path, event_times_from_calendar
from sr.evidence.sources.alpaca_news import AlpacaNewsSource
from sr.horizon.features import publish_at
from sr.horizon.labels import sessions_of
from sr.train.train import load_dataset

START = datetime(2026, 4, 29, tzinfo=UTC)
TICKERS = ["NVDA", "AMD", "AVGO", "MU", "AAPL", "AMZN", "TSLA", "SPCX"]
CACHE = repo_root() / "data" / "news" / "alpaca_items.parquet"
QY = {"p10": 0.10, "p50": 0.50, "p90": 0.90}


def _ms() -> Any:
    p = Path(__file__).with_name("horizon_movesize_experiment.py")
    spec = importlib.util.spec_from_file_location("movesize", p)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fetch(end: datetime) -> pd.DataFrame:
    src = AlpacaNewsSource(symbols=TICKERS)
    src.max_pages = 400
    rows = []
    t = START
    while t < end:
        u = min(t + timedelta(days=7), end)
        for n in src.items(TICKERS, t, u):
            rows.append({"id": str(n.get("id")), "created_at": n.get("created_at"),
                         "symbols": ",".join(str(s).upper() for s in n.get("symbols") or [])})  # fmt: skip
        t = u
    f = pd.DataFrame(rows).drop_duplicates("id")
    f["created_at"] = pd.to_datetime(f["created_at"], utc=True)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    f.to_parquet(CACHE)
    return f


def news_counts(items: pd.DataFrame, sessions: list[Any]) -> pd.DataFrame:
    pub = [pd.Timestamp(publish_at(d)) for d in sessions]
    out = []
    for tk in TICKERS:
        ts = np.sort(items.loc[items["symbols"].str.split(",").apply(lambda s, tk=tk: tk in s), "created_at"]
                     .dt.as_unit("ns").astype("int64").to_numpy())  # fmt: skip
        for i, d in enumerate(sessions):
            lo = pub[i - 1].value if i else pub[i].value - 86_400 * 10**9
            n = int(np.searchsorted(ts, pub[i].value, side="right") - np.searchsorted(ts, lo, side="right"))
            out.append({"security_id": f"sec_{tk.lower()}", "session_date": d, "news_1d": n})
    f = pd.DataFrame(out).sort_values(["security_id", "session_date"])
    f["lg"] = np.log1p(f["news_1d"])
    f["news_z"] = f["lg"] - f.groupby("security_id")["lg"].transform(
        lambda s: s.shift(1).rolling(20, min_periods=10).mean()
    )
    return f


def run(conn: Any, ds: str, items: pd.DataFrame, ms: Any) -> dict[str, Any]:
    row, frame = load_dataset(conn, ds)
    k = sessions_of(str(row["target_id"]))
    times = event_times_from_calendar(pd.read_parquet(calendar_path()))
    kept = frame[frame["exclusion"].isna()].reset_index(drop=True)
    kept = kept[kept["session_date"] >= START.date()].reset_index(drop=True)
    kept = ms.add_inputs(conn, kept, times, k)
    sess = sorted(kept["session_date"].unique())
    kept = kept.merge(news_counts(items, sess)[["security_id", "session_date", "news_1d", "news_z"]],
                      on=["security_id", "session_date"], how="left")  # fmt: skip
    kept = kept[kept["news_z"].notna() & kept["f_vix_level"].notna()].reset_index(drop=True)
    if k > 1:  # non-overlapping windows only
        order = {d: i for i, d in enumerate(sorted(kept["session_date"].unique()))}
        kept = kept[[order[d] % k == 0 for d in kept["session_date"]]].reset_index(drop=True)
    mid = sorted(kept["session_date"].unique())[len(kept["session_date"].unique()) // 2]
    tr, te = kept[kept["session_date"] < mid], kept[kept["session_date"] >= mid]
    y_tr, y_te = tr["relative_pp"].astype(float).to_numpy(), te["relative_pp"].astype(float).to_numpy()
    c = float(np.median(y_tr**2)) * 0.01
    res: dict[str, Any] = {"dataset": ds, "target": row["target_id"], "rows_fit": len(tr), "rows_test": len(te),
                           "split_at": str(mid), "news_per_row_mean": round(float(kept["news_1d"].mean()), 2)}  # fmt: skip
    losses = {}
    for name, extra in (("without_news", False), ("with_news", True)):

        def X(f: pd.DataFrame, extra: bool = extra) -> np.ndarray:
            x = ms.vol_design(f, True)
            return np.column_stack([x, f["news_z"].astype(float).to_numpy()]) if extra else x

        beta = np.linalg.lstsq(X(tr), np.log(y_tr**2 + c), rcond=None)[0]
        s_tr, s_te = np.exp(X(tr) @ beta / 2), np.exp(X(te) @ beta / 2)
        mult = {q: float(np.quantile(y_tr / s_tr, t)) for q, t in QY.items()}
        loss = np.mean([ms.pinball(y_te, mult[q] * s_te, t) for q, t in QY.items()], axis=0)
        losses[name] = loss
        res[name] = {"pinball": round(float(loss.mean()), 4)} | (
            {"news_coef": round(float(beta[-1]), 3)} if extra else {}
        )
    months = [str(d)[:7] for d in te["session_date"]]
    res["with_vs_without"] = ms.ci(losses["with_news"] - losses["without_news"], months)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    items = fetch(datetime.now(UTC)) if a.refresh or not CACHE.exists() else pd.read_parquet(CACHE)
    ms = _ms()
    with connect() as conn:
        res = [run(conn, d, items, ms) for d in a.datasets]
    text = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as fh:
            fh.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
