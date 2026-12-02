"""Cboe VIX daily history, free public file (OQ-89): one row per session, OPEN / HIGH / LOW / CLOSE since 1990.

Stored as daily_bars of `sec_vix` (an index: no volume, no splits or dividends), source `src_cboe`.

Point in time:
- the VIX settles at 16:15 ET (15 minutes after the equity close), so official_close_ts = close + `close_lag_min`;
- Cboe publishes the file some time after that (it held the previous session at 08:18 ET on 2026-12-02); the backfill
  therefore makes a session available only at the NEXT session's open (`backfill_available`: next_open), and routine
  updates make it available at the fetch time (received_at = available_at = now);
- features read only VIX sessions strictly before the forecast's own session (sr.horizon.features.vix_features), so the
  16:30 forecast never depends on when Cboe happened to post the day's value.
"""

from __future__ import annotations

import io
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn

SOURCE_ID = "src_cboe"
SECURITY_ID = "sec_vix"

Fetch = Callable[[str], bytes]


def cfg() -> dict[str, Any]:
    return dict(load("marketdata")["cboe_vix"])


def urllib_fetch(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (baam-stock-research)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # follows Cboe's redirect to its API host
        out: bytes = r.read()
        return out


class VixDaily:
    source_id = SOURCE_ID

    def __init__(
        self, fetch: Fetch | None = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.fetch = fetch or urllib_fetch
        self.clock = clock

    def raw(self) -> pd.DataFrame:
        f = pd.read_csv(io.BytesIO(self.fetch(str(cfg()["url"]))))
        f.columns = [c.strip().lower() for c in f.columns]
        f["session_date"] = pd.to_datetime(f["date"], format="%m/%d/%Y").dt.date
        return f

    def bars(self, start: date, end: date, backfill: bool = False) -> pd.DataFrame:
        """Sessions in [start, end] on the exchange calendar whose settlement time has passed."""
        from sr.horizon.bars import COLS

        now = self.clock()
        cal = get_calendar()
        lag = timedelta(minutes=int(cfg()["close_lag_min"]))
        f = self.raw()
        f = f[(f["session_date"] >= start) & (f["session_date"] <= end)]
        rows = []
        for r in f.to_dict("records"):
            day: date = r["session_date"]
            s = cal.session(day)
            if s.close_at is None:  # not an equity session (the calendar decides which days exist)
                continue
            official = s.close_at + lag
            if official > now:
                continue
            if backfill:
                nxt = next(iter(cal.open_sessions(day + timedelta(days=1), day + timedelta(days=10))))
                seen = max(official, min(nxt.open_at or official, now))  # never later than the fetch itself
            else:
                seen = now
            rows.append({"security_id": SECURITY_ID, "session_date": day, "open": float(r["open"]),
                         "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]),
                         "official_close_ts": official, "volume": None, "split_ratio": 1.0, "dividend_cash": 0.0,
                         "received_at": seen, "available_at": seen})  # fmt: skip
        out = pd.DataFrame(rows, columns=COLS)
        return out.sort_values("session_date").reset_index(drop=True)


def update_vix(conn: Conn, source: VixDaily, end: date, backfill_from: date | None = None) -> dict[str, Any]:
    """Append new VIX sessions (and value corrections as new versions; a re-read of an unchanged session is left
    alone, so a stored session is never re-timed). Routine: the last `lookback_days`; backfill: from
    `backfill_from`. Returns ingest counts, the newest stored session and whether the session before `end` is
    missing (Cboe had not posted it)."""
    from sr.horizon.bars import ingest_bars

    cal = get_calendar()
    start = backfill_from or end - timedelta(days=int(cfg()["lookback_days"]))
    f = source.bars(start, end, backfill=backfill_from is not None)
    counts = ingest_bars(conn, f, SOURCE_ID)
    last = conn.execute(
        "select max(session_date) d from daily_bars where security_id = %s", (SECURITY_ID,)
    ).fetchone()
    prev = [s.session_date for s in cal.open_sessions(end - timedelta(days=10), end - timedelta(days=1))]
    need = prev[-1] if prev else None
    have = last["d"] if last else None
    return {"counts": counts, "last": None if have is None else have.isoformat(),
            "missing_prev": need is not None and (have is None or have < need)}  # fmt: skip
