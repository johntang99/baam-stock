"""FINRA Reg SHO daily short-sale volume, free public files (OQ-102). Research input; no database table.

FINRA publishes, per trade-reporting facility and day, the short and total volume reported off-exchange
(cdn.finra.org/equity/regsho/daily/<FAC>shvol<YYYYMMDD>.txt). The facilities sum exactly to the consolidated CNMS file
(checked on 2025-12-03 for NVDA), and CNMS only exists from 2018-08, so every day is the sum of the facility files
that exist that day (a 403 = the facility did not exist yet). Rows are kept for the configured symbols only, in a
parquet cache (`config/marketdata.yaml finra.cache`), with available_at = the session date at `available_time_et`
(FINRA posts after the close): a 16:30 forecast on D can therefore only use D-1 and earlier.
"""

from __future__ import annotations

import io
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from datetime import time as dtime
from pathlib import Path
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.calendar.calendar import et_to_utc
from sr.config import load, repo_root

Get = Callable[[str], bytes | None]  # None = not published (403 / 404)
COLS = [
    "session_date",
    "symbol",
    "short_volume",
    "short_exempt_volume",
    "total_volume",
    "facilities",
    "available_at",
]


def cfg() -> dict[str, Any]:
    return dict(load("marketdata")["finra"])


def cache_path() -> Path:
    return repo_root() / str(cfg()["cache"])


def http_get(url: str, retries: int = 4) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": str(cfg()["user_agent"])})
    for i in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (fixed https host)
                return bytes(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            if i == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if i == retries - 1:
                raise
        time.sleep(2**i)
    return None


def available_at(d: date) -> datetime:
    h, m = str(cfg()["available_time_et"]).split(":")
    return et_to_utc(d, dtime(int(h), int(m)))


def fetch_day(d: date, symbols: Sequence[str], get: Get = http_get) -> pd.DataFrame:
    """One session: the facility files summed per symbol (only `symbols`)."""
    c = cfg()
    want = set(symbols)
    parts, facs = [], []
    for fac in c["facilities"]:
        raw = get(f"{c['base_url']}/{fac}shvol{d:%Y%m%d}.txt")
        if raw is None:
            continue
        f = pd.read_csv(io.BytesIO(raw), sep="|", dtype={"Symbol": str})
        f = f[f["Symbol"].isin(want)]
        facs.append(fac)
        parts.append(f[["Symbol", "ShortVolume", "ShortExemptVolume", "TotalVolume"]])
    if not facs:
        return pd.DataFrame(columns=COLS)
    g = pd.concat(parts).groupby("Symbol", as_index=False).sum()
    return pd.DataFrame({"session_date": d, "symbol": g["Symbol"], "short_volume": g["ShortVolume"].astype(float),
                         "short_exempt_volume": g["ShortExemptVolume"].astype(float),
                         "total_volume": g["TotalVolume"].astype(float), "facilities": ",".join(facs),
                         "available_at": pd.Timestamp(available_at(d))})  # fmt: skip


def sync(start: date, end: date, symbols: Sequence[str] | None = None, get: Get = http_get,
         workers: int | None = None, path: Path | None = None) -> dict[str, Any]:  # fmt: skip
    """Fetch the open sessions in [start, end] missing from the cache (stored sessions are never re-read; FINRA does
    not revise these files) and append them. Returns counts."""
    c = cfg()
    p = path or cache_path()
    syms = list(symbols or [s for s in load("jobs")["daily_data"]["bar_symbols"]])
    have = pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=COLS)
    done = set(have["session_date"]) if len(have) else set()
    days = [s.session_date for s in get_calendar().open_sessions(start, end) if s.session_date not in done]
    with ThreadPoolExecutor(max_workers=workers or int(c["workers"])) as ex:
        got = list(ex.map(lambda d: fetch_day(d, syms, get), days))
    new = [g for g in got if len(g)]
    missing = [d.isoformat() for d, g in zip(days, got, strict=True) if not len(g)]
    if new:
        out = pd.concat([have, *new], ignore_index=True) if len(have) else pd.concat(new, ignore_index=True)
        out = out.sort_values(["session_date", "symbol"]).reset_index(drop=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(p)
    return {"sessions_fetched": len(new), "sessions_missing": missing[:20], "n_missing": len(missing),
            "rows_added": int(sum(len(g) for g in new)), "cache": str(p)}  # fmt: skip


def load_cache(as_of: datetime, path: Path | None = None) -> pd.DataFrame:
    """The cached rows available by `as_of` (rows published later are dropped here, never read)."""
    p = path or cache_path()
    if not p.exists():
        return pd.DataFrame(columns=COLS)
    f = pd.read_parquet(p)
    return f[pd.to_datetime(f["available_at"], utc=True) <= pd.Timestamp(as_of)].reset_index(drop=True)
