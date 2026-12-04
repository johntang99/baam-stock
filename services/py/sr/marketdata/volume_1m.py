"""1-minute traded volume for training (OQ-93; vlf-0.1). REAL vendor data: internal use only, git-ignored cache.

Source: the bought Databento ohlcv-1m bars (config `databento.minute_volume`): XNAS.ITCH 2023-11-27 → 2024-06 (Nasdaq
venue only) and XNAS.BASIC 2024-07 → (Nasdaq Basic: Nasdaq venues + FINRA / Nasdaq TRF). The two cover different
venues, so volume levels jump at the switch; every row keeps its `source` and features compare only like with like.

An ohlcv-1m bar is stamped at its START (`ts_event`); it is complete, and so usable, only at its end. The cache keeps
regular-session bars only, as `bar_end` (UTC) and `minute` = minutes from the session open to the bar end (1..390;
a half day stops at 210). Volumes are back-adjusted to today's share count for the configured splits (a pre-split
share is `ratio` post-split shares), so a split does not look like a volume jump. Training only: there is no live
volume source, and inference refuses volume features (sr.features.volume_feats).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from sr.calendar import get_calendar

CACHE_COLS = ["session_date", "symbol", "source", "bar_end", "minute", "volume"]


def bars_to_cache(
    raw: pd.DataFrame, source: str, factors: dict[str, list[tuple[date, float]]]
) -> pd.DataFrame:
    """raw ohlcv-1m records (ts_event = bar start, UTC; symbol; volume) -> regular-session cache rows. Pure."""
    if raw.empty:
        return pd.DataFrame(columns=CACHE_COLS)
    f = raw[["ts_event", "symbol", "volume"]].copy()
    f["ts_event"] = pd.to_datetime(f["ts_event"], utc=True)
    f["session_date"] = f["ts_event"].dt.tz_convert("America/New_York").dt.date
    cal = get_calendar()
    opens: dict[date, pd.Timestamp] = {}
    closes: dict[date, pd.Timestamp] = {}
    for d in f["session_date"].unique():
        s = cal.session(d)
        if s.is_open and s.open_at is not None and s.close_at is not None:
            opens[d], closes[d] = pd.Timestamp(s.open_at), pd.Timestamp(s.close_at)
    f = f[f["session_date"].isin(list(opens))]
    op = pd.to_datetime(f["session_date"].map(opens), utc=True)
    cl = pd.to_datetime(f["session_date"].map(closes), utc=True)
    f = f[(f["ts_event"] >= op) & (f["ts_event"] < cl)].copy()
    f["bar_end"] = f["ts_event"] + pd.Timedelta(minutes=1)
    f["minute"] = (
        (f["bar_end"] - pd.to_datetime(f["session_date"].map(opens), utc=True)).dt.total_seconds() // 60
    ).astype("int16")
    f["volume"] = f["volume"].astype(float)
    for sym, items in factors.items():
        w = f["symbol"] == sym
        if not w.any():
            continue
        k = pd.Series(1.0, index=f.index[w])
        for ex, ratio in items:
            k[f.loc[w, "session_date"] < ex] *= ratio
        f.loc[w, "volume"] = f.loc[w, "volume"] * k
    f["source"] = source
    f["bar_end"] = f["bar_end"].dt.as_unit("us")
    out = f[CACHE_COLS].drop_duplicates(subset=["session_date", "symbol", "minute"], keep="last")
    return out.sort_values(["symbol", "session_date", "minute"]).reset_index(drop=True)


def cache_path(root: Path | None = None) -> Path:
    from sr.marketdata.providers.databento import cache_dir

    return (root or cache_dir()) / "cache" / "volume_1m.parquet"


def build_volume_cache(root: Path | None = None, force: bool = False) -> dict[str, Any]:
    """raw/ ohlcv-1m DBN files (config databento.minute_volume) -> cache/volume_1m.parquet. Free (local files)."""
    from sr.marketdata.providers import databento as dbx

    base = root or dbx.cache_dir()
    out = cache_path(base)
    if out.exists() and not force:
        f = pd.read_parquet(out, columns=["session_date"])
        return {"skipped": True, "rows": len(f), "path": str(out)}
    by = dbx._raw_by_schema(base / "raw")
    factors = dbx.split_factors()
    parts: list[pd.DataFrame] = []
    report: dict[str, Any] = {"files": 0}
    for k in dbx.cfg().get("minute_volume", []):
        key = f"{k['dataset']}|{k['schema']}"
        for p in by.get(key, []):
            if not p.exists():
                continue
            parts.append(bars_to_cache(dbx._read_dbn(p), str(k["dataset"]), factors))
            report["files"] += 1
    f = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=CACHE_COLS)
    # a later file wins on overlap (none expected: the requests are back to back)
    f = f.drop_duplicates(subset=["session_date", "symbol", "minute"], keep="last")
    f = f.sort_values(["symbol", "session_date", "minute"]).reset_index(drop=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    f.to_parquet(out, index=False)
    report |= {
        "rows": len(f),
        "sessions": int(f["session_date"].nunique()),
        "from": str(f["session_date"].min()) if len(f) else None,
        "to": str(f["session_date"].max()) if len(f) else None,
        "by_source": {str(s): int(n) for s, n in f.groupby("source")["session_date"].nunique().items()},
        "path": str(out),
    }
    return report


def sessions_of(cache: pd.DataFrame) -> Sequence[date]:
    return sorted(cache["session_date"].unique())
