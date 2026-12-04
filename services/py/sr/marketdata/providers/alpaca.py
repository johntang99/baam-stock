"""Alpaca market data, free plan: consolidated (SIP) daily bars for the daily shadow forecasts (OQ-88).

The free plan serves SIP history once it is older than 15 minutes. Its raw daily close matched the listing-exchange
official close (the Databento closing cross) on every one of 4,556 bars, 2025-11-03 → 2026-11-25, 17 symbols
(docs/acceptance/alpaca_sip_check.md). So it continues the Databento daily history after the cache ends.

- Read-only market-data endpoint; the paper keys (ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY) authenticate it.
  Keys come from the environment only and are never logged.
- A session is taken only once `min_after_close_min` has passed since its close (a bar fetched earlier would be
  partial); received_at = available_at = the fetch time (point in time; never earlier than the data existed).
- Splits: raw prices, so the same rule as the Databento loader applies: a close-to-close jump near a whole ratio
  must be listed in config/marketdata.yaml `databento.splits`, or the symbol is refused whole (never guessed).
- Dividends (OQ-89): cash dividends from the free corporate-actions endpoint, in raw (as-paid) dollars per share like
  the raw prices. Alpaca's own bars carry them on the ex-date; `apply_dividends()` adds them to stored bars of other
  sources (the Databento history) as a new bar version with the prices and source unchanged. Alpaca gives no
  declaration date; a dividend is always declared before its ex-date, so the corrected version keeps the bar's own
  received_at / available_at (the dividend was public by the time the ex-date bar existed).
- `update_daily_bars()` never replaces a session whose newest bar came from another source: the Databento history
  stays as loaded and Alpaca only appends later sessions (and corrects its own).
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn

SOURCE_ID = "src_alpaca"
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
ACTIONS_URL = "https://data.alpaca.markets/v1/corporate-actions"
KEY_ENV, SECRET_ENV = "ALPACA_PAPER_KEY_ID", "ALPACA_PAPER_SECRET_KEY"

Http = Callable[[str], dict[str, Any]]  # url -> parsed JSON


def cfg() -> dict[str, Any]:
    return dict(load("marketdata")["alpaca"])


def urllib_get(key_id: str, secret: str, timeout: float = 30.0, retries: int = 5) -> Http:
    headers = {
        "APCA-API-KEY-ID": key_id,
        "APCA-API-SECRET-KEY": secret,
        "User-Agent": "baam-stock-research/1.0",
    }

    def get(url: str) -> dict[str, Any]:
        for attempt in range(retries + 1):
            try:
                with urllib.request.urlopen(
                    urllib.request.Request(url, headers=headers), timeout=timeout
                ) as r:
                    out: dict[str, Any] = json.loads(r.read())
                    return out
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < retries:  # rate limit: wait and retry
                    time.sleep(min(60, 5 * 2**attempt))
                    continue
                raise
        raise RuntimeError("unreachable")

    return get


def http_from_env() -> Http:
    key, secret = os.environ.get(KEY_ENV), os.environ.get(SECRET_ENV)
    if not key or not secret:
        raise RuntimeError(f"{KEY_ENV} / {SECRET_ENV} are not set (Alpaca market data)")
    return urllib_get(key, secret)


def _div_map(div: pd.DataFrame) -> dict[tuple[str, date], float]:
    return {(str(r["symbol"]), r["ex_date"]): float(r["amount"]) for r in div.to_dict("records")}


def _splits() -> dict[tuple[str, date], float]:
    return {(str(x["symbol"]), pd.Timestamp(x["ex_date"]).date()): float(x["ratio"])
            for x in load("marketdata")["databento"]["splits"] if x.get("status") in ("proposed", "confirmed")}  # fmt: skip


class AlpacaDailyBars:
    """DailyBarSource (sr.horizon.bars) over Alpaca's free SIP daily bars."""

    source_id = SOURCE_ID

    def __init__(
        self, http: Http | None = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.http = http or http_from_env()
        self.clock = clock
        self.refused: dict[str, list[dict[str, Any]]] = {}

    def raw(self, symbols: Sequence[str], start: date, end: date) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        token = None
        # the free plan refuses SIP data from the last 15 minutes: the request ends `delay_min` before now
        stop = min(
            pd.Timestamp(end + timedelta(days=1), tz="America/New_York").tz_convert("UTC"),
            pd.Timestamp(self.clock()) - pd.Timedelta(minutes=int(cfg()["delay_min"])),
        )
        while True:
            p = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start.isoformat(),
                 "end": stop.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "raw", "feed": cfg()["feed"], "limit": 10000}  # fmt: skip
            if token:
                p["page_token"] = token
            j = self.http(BARS_URL + "?" + urllib.parse.urlencode(p))
            for sym, bars in (j.get("bars") or {}).items():
                rows += [{"symbol": sym, **b} for b in bars]
            token = j.get("next_page_token")
            if not token:
                break
        f = pd.DataFrame(rows, columns=["symbol", "t", "o", "h", "l", "c", "v"])
        f["session_date"] = pd.to_datetime(f["t"], utc=True).dt.tz_convert("America/New_York").dt.date
        return f

    def dividends(self, symbols: Sequence[str], start: date, end: date) -> pd.DataFrame:
        """Cash dividends with ex-date in [start, end]: symbol, ex_date, amount (summed per ex-date, specials included:
        the total-return index counts every cash payment)."""
        rows: list[dict[str, Any]] = []
        token = None
        while True:
            p = {"symbols": ",".join(symbols), "types": "cash_dividend", "start": start.isoformat(),
                 "end": end.isoformat(), "limit": 1000}  # fmt: skip
            if token:
                p["page_token"] = token
            j = self.http(ACTIONS_URL + "?" + urllib.parse.urlencode(p))
            rows += (j.get("corporate_actions") or {}).get("cash_dividends") or []
            token = j.get("next_page_token")
            if not token:
                break
        f = pd.DataFrame(rows, columns=["symbol", "ex_date", "rate"])
        f["ex_date"] = pd.to_datetime(f["ex_date"]).dt.date
        f = f[(f["ex_date"] >= start) & (f["ex_date"] <= end) & (f["rate"].astype(float) > 0)]
        f["rate"] = f["rate"].astype(float)
        g = f.groupby(["symbol", "ex_date"])["rate"].sum()
        return pd.DataFrame(
            {"symbol": [k[0] for k in g.index], "ex_date": [k[1] for k in g.index], "amount": g.to_numpy()}
        )

    def bars(self, security_ids: Sequence[str], start: date, end: date) -> pd.DataFrame:
        from sr.horizon.bars import COLS
        from sr.marketdata.providers.databento import split_candidates

        now = self.clock()
        cal = get_calendar()
        settle = timedelta(minutes=int(cfg()["min_after_close_min"]))
        syms = [s.removeprefix("sec_").upper() for s in security_ids]
        f = self.raw(syms, start, end)
        f = f[(f["session_date"] >= start) & (f["session_date"] <= end)]
        close_at: dict[date, datetime] = {}
        for d in f["session_date"].unique():
            t = cal.session(d).close_at
            if t is not None and t + settle <= now:  # a closed session whose bar has settled
                close_at[d] = t
        f = f[f["session_date"].isin(list(close_at))].copy()
        known = _splits()
        self.refused = {}
        for c in split_candidates(f.rename(columns={"c": "close"})[["symbol", "session_date", "close"]]):
            if (c["symbol"], c["ex_date"]) not in known:
                self.refused.setdefault(c["symbol"], []).append(c)
        f = f[~f["symbol"].isin(self.refused)]
        div = _div_map(self.dividends(syms, start, end)) if len(f) else {}
        out = pd.DataFrame(
            {
                "security_id": "sec_" + f["symbol"].str.lower(),
                "session_date": f["session_date"],
                "open": f["o"].astype(float),
                "high": f["h"].astype(float),
                "low": f["l"].astype(float),
                "close": f["c"].astype(float),
                "official_close_ts": [close_at[d] for d in f["session_date"]],
                "volume": [int(v) for v in f["v"]],
                "split_ratio": [
                    known.get((s, d), 1.0) for s, d in zip(f["symbol"], f["session_date"], strict=True)
                ],
                "dividend_cash": [
                    div.get((s, d), 0.0) for s, d in zip(f["symbol"], f["session_date"], strict=True)
                ],
                "received_at": now,
                "available_at": now,
            }
        )
        return out[COLS].sort_values(["security_id", "session_date"]).reset_index(drop=True)


def update_daily_bars(
    conn: Conn, source: AlpacaDailyBars, security_ids: Sequence[str], end: date
) -> dict[str, Any]:
    """Append the sessions after each security's history (plus re-check the last `recheck_sessions` of this source's
    own bars). Sessions whose newest bar came from another source are left alone. Returns ingest counts, the sessions
    still missing for `end` (closed but not served yet) and the refused symbols."""
    from sr.horizon.bars import ingest_bars

    cal = get_calendar()
    back = int(cfg()["recheck_sessions"])
    rows = conn.execute(
        """select distinct on (security_id, session_date) security_id, session_date, source_id from daily_bars
            where security_id = any(%s) and session_date >= %s order by security_id, session_date, bar_version desc""",
        (list(security_ids), end - timedelta(days=int(cfg()["lookback_days"]))),
    ).fetchall()
    newest = pd.DataFrame([dict(r) for r in rows], columns=["security_id", "session_date", "source_id"])
    other = set(zip(newest.loc[newest["source_id"] != SOURCE_ID, "security_id"],
                    newest.loc[newest["source_id"] != SOURCE_ID, "session_date"], strict=True))  # fmt: skip
    last = newest["session_date"].max() if len(newest) else end - timedelta(days=int(cfg()["lookback_days"]))
    sessions = [s.session_date for s in cal.open_sessions(last - timedelta(days=3 * back + 7), end)]
    first_new = next((i for i, d in enumerate(sessions) if d > last), len(sessions))
    start = sessions[max(0, first_new - back)] if sessions else end  # re-check this source's last few bars
    f = source.bars(security_ids, start, end)
    keep = [(s, d) not in other for s, d in zip(f["security_id"], f["session_date"], strict=True)]
    counts = ingest_bars(conn, f[keep].reset_index(drop=True), SOURCE_ID)
    counts["dividends"] = apply_dividends(conn, source, security_ids, start, end)["corrected"]
    closed = cal.session(end).close_at
    have = set(f.loc[f["session_date"] == end, "security_id"])
    missing = [] if closed is None else sorted(set(security_ids) - have - {s for s, d in other if d == end})
    return {"counts": counts, "from": start.isoformat(), "to": end.isoformat(), "missing": missing,
            "refused": source.refused}  # fmt: skip


def backfill_daily_bars(
    conn: Conn, source: AlpacaDailyBars, security_ids: Sequence[str], start: date, end: date
) -> dict[str, Any]:
    """History for securities added after the Databento daily load (OQ-92: batch3 and the megacap peers): Alpaca's
    free SIP bars for [start, end], only for sessions a security has no bar for yet (stored history from any source
    is never replaced). A close jump that is not a configured split refuses the whole symbol (as in daily updates)."""
    from sr.horizon.bars import ingest_bars

    have = {
        (r["security_id"], r["session_date"])
        for r in conn.execute(
            "select distinct security_id, session_date from daily_bars where security_id = any(%s)",
            (list(security_ids),),
        ).fetchall()
    }
    f = source.bars(security_ids, start, end)
    keep = [(s, d) not in have for s, d in zip(f["security_id"], f["session_date"], strict=True)]
    counts = ingest_bars(conn, f[keep].reset_index(drop=True), SOURCE_ID)
    per = f[keep].groupby("security_id")["session_date"].agg(["count", "min", "max"])
    return {"counts": counts, "refused": source.refused,
            "per_security": {k: {"sessions": int(v["count"]), "from": v["min"].isoformat(), "to": v["max"].isoformat()}
                             for k, v in per.iterrows()}}  # fmt: skip


def apply_dividends(
    conn: Conn, source: AlpacaDailyBars, security_ids: Sequence[str], start: date, end: date
) -> dict[str, Any]:
    """Set dividend_cash on the stored ex-date bars (any source) from Alpaca's cash dividends: a new bar version with
    the same prices, source, received_at and available_at (see the module note). Bars already right are left alone;
    a dividend whose ex-date bar is not stored yet is skipped (the bar, when it arrives, carries it)."""
    from sr.horizon.bars import COLS

    syms = [s.removeprefix("sec_").upper() for s in security_ids]
    div = source.dividends(syms, start, end)
    out: dict[str, Any] = {"corrected": 0, "unchanged": 0, "no_bar": 0, "n": len(div)}
    if div.empty:
        return out
    want = {("sec_" + s.lower(), d): amt for (s, d), amt in _div_map(div).items()}
    rows = conn.execute(
        """select distinct on (security_id, session_date) * from daily_bars
            where security_id = any(%s) and session_date = any(%s)
            order by security_id, session_date, bar_version desc""",
        (sorted({k[0] for k in want}), sorted({k[1] for k in want})),
    ).fetchall()
    have = {(r["security_id"], r["session_date"]): dict(r) for r in rows}
    new = []
    for k, amt in want.items():
        r = have.get(k)
        if r is None:
            out["no_bar"] += 1
        elif abs(float(r["dividend_cash"]) - amt) < 1e-9:
            out["unchanged"] += 1
        else:
            new.append({**{c: r[c] for c in COLS}, "dividend_cash": amt, "bar_version": int(r["bar_version"]) + 1,
                        "source_id": r["source_id"]})  # fmt: skip
    cols = [*COLS, "bar_version", "source_id"]
    with conn.cursor() as cur, cur.copy(f"copy daily_bars ({', '.join(cols)}) from stdin") as cp:
        for r in new:
            cp.write_row([r[c] for c in cols])
    out["corrected"] = len(new)
    return out
