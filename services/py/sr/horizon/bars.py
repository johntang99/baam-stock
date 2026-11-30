"""Daily bars (contract-1.0 daily_bars; DP 5.02; AC-63; OQ-75).

- DailyBarSource: what a vendor adapter returns (D-13 not chosen; only the synthetic source exists, no keys).
- ingest_bars(): append-only; an unchanged bar is skipped, a changed one becomes bar_version n+1 (a correction).
- load_bars(): the newest version of each bar that was AVAILABLE by as_of; a frame stamped later raises.
- with_index(): total-return index per security from the raw close and the session's ex-date split / dividend factors
  (value of one share held through splits with dividends reinvested at the close); window returns are index ratios,
  so a split inside a window is never a fake drop and the raw close stays as delivered.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import numpy as np
import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn
from sr.timeguard import assert_not_after, ensure_utc

COLS = ["security_id", "session_date", "open", "high", "low", "close", "official_close_ts", "volume", "split_ratio",
        "dividend_cash", "received_at", "available_at"]  # fmt: skip
COMPARE = ["open", "high", "low", "close", "volume", "split_ratio", "dividend_cash"]


class DailyBarSource(Protocol):
    source_id: str

    def bars(self, security_ids: Sequence[str], start: date, end: date) -> pd.DataFrame: ...


class SyntheticDailyBars:
    """SYNTHETIC (虚构) daily bars: a common factor plus idiosyncratic noise, a small mean-reverting component in the
    20-session relative move (so models have something to find, strength `signal`), optional splits and dividends.
    Bars are available `bars_available_after_close_min` after the official close."""

    source_id = "src_fixture_synthetic"

    def __init__(
        self,
        security_ids: Sequence[str],
        start: date,
        end: date,
        seed: int = 7,
        signal: float = 0.0,
        splits: dict[tuple[str, date], float] | None = None,
        dividends: dict[tuple[str, date], float] | None = None,
    ) -> None:
        self.ids = list(security_ids)
        self.start, self.end, self.seed, self.signal = start, end, seed, signal
        self.splits, self.dividends = splits or {}, dividends or {}
        self._frame: pd.DataFrame | None = None

    def _build(self) -> pd.DataFrame:
        cal = get_calendar()
        sess = cal.open_sessions(self.start, self.end)
        rng = np.random.default_rng(self.seed)
        n, k = len(sess), len(self.ids)
        market = rng.normal(0.0003, 0.012, n)
        idio = rng.normal(0, 0.016, (n, k))
        beta = rng.uniform(0.8, 1.4, k)
        lag = int(load("horizon")["window"]["bars_available_after_close_min"])
        price = np.full(k, 100.0) * rng.uniform(0.5, 2.0, k)
        tr = np.ones(k)
        hist: list[np.ndarray] = []
        rows = []
        for t, s in enumerate(sess):
            rel_mom = np.zeros(k)
            if len(hist) >= 20:
                w = np.log(np.asarray(hist[-20:])).sum(axis=0)
                rel_mom = w - w.mean()
            r = beta * market[t] + idio[t] - self.signal * rel_mom / 20
            tr_new = tr * np.exp(r)
            hist.append(tr_new / tr)
            tr = tr_new
            for j, sid in enumerate(self.ids):
                ratio = float(self.splits.get((sid, s.session_date), 1.0))
                div = float(self.dividends.get((sid, s.session_date), 0.0))
                prev = price[j]
                # value per pre-ex share = close * ratio + dividend: the close follows the total return
                close = max((prev * float(np.exp(r[j])) - div) / ratio, 0.01)
                price[j] = close
                assert s.close_at is not None
                rows.append({
                    "security_id": sid, "session_date": s.session_date, "open": round(prev / ratio, 6),
                    "high": round(max(prev / ratio, close) * 1.005, 6), "low": round(min(prev / ratio, close) * 0.995, 6),
                    "close": round(close, 6), "official_close_ts": s.close_at, "volume": int(rng.integers(1_000_000, 50_000_000)),
                    "split_ratio": ratio, "dividend_cash": div, "received_at": s.close_at + timedelta(minutes=1),
                    "available_at": s.close_at + timedelta(minutes=lag),
                })  # fmt: skip
        return pd.DataFrame(rows, columns=COLS)

    def bars(self, security_ids: Sequence[str], start: date, end: date) -> pd.DataFrame:
        if self._frame is None:
            self._frame = self._build()
        f = self._frame
        return f[
            f["security_id"].isin(security_ids) & (f["session_date"] >= start) & (f["session_date"] <= end)
        ].copy()


def ingest_bars(conn: Conn, frame: pd.DataFrame, source_id: str) -> dict[str, int]:
    """Append-only. Returns counts {inserted, corrected, unchanged}."""
    out = {"inserted": 0, "corrected": 0, "unchanged": 0}
    if frame.empty:
        return out
    secs = sorted(frame["security_id"].unique())
    cur = {
        (r["security_id"], r["session_date"]): dict(r)
        for r in conn.execute(
            """select distinct on (security_id, session_date) * from daily_bars
                where security_id = any(%s) and session_date between %s and %s
                order by security_id, session_date, bar_version desc""",
            (secs, frame["session_date"].min(), frame["session_date"].max()),
        ).fetchall()
    }
    rows = []
    for r in frame.to_dict("records"):
        prev = cur.get((r["security_id"], r["session_date"]))
        if prev is not None:
            same = all(
                (prev[c] is None and r[c] is None) or (prev[c] is not None and r[c] is not None and abs(float(prev[c]) - float(r[c])) < 1e-9)
                for c in COMPARE
            )  # fmt: skip
            if same:
                out["unchanged"] += 1
                continue
            r["bar_version"] = int(prev["bar_version"]) + 1
            out["corrected"] += 1
        else:
            r["bar_version"] = 1
            out["inserted"] += 1
        rows.append(r)
    cols = [*COLS, "bar_version", "source_id"]
    with conn.cursor() as cur_, cur_.copy(f"copy daily_bars ({', '.join(cols)}) from stdin") as cp:
        for r in rows:
            cp.write_row([r.get(c) if c != "source_id" else source_id for c in cols])
    return out


def load_bars(
    conn: Conn, security_ids: Sequence[str], start: date, end: date, as_of: datetime
) -> pd.DataFrame:
    """The newest bar version per (security, session) available by as_of."""
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = conn.execute(
        """select distinct on (security_id, session_date) security_id, session_date, open, high, low, close,
                  official_close_ts, volume, split_ratio, dividend_cash, received_at, available_at, bar_version
             from daily_bars where security_id = any(%s) and session_date between %s and %s and available_at <= %s
            order by security_id, session_date, bar_version desc""",
        (list(security_ids), start, end, t),
    ).fetchall()
    f = pd.DataFrame([dict(r) for r in rows], columns=[*COLS, "bar_version"])
    if len(f):
        assert_not_after(pd.to_datetime(f["available_at"], utc=True), as_of, "daily bars")
        for c in ("open", "high", "low", "close", "split_ratio", "dividend_cash"):
            f[c] = f[c].astype(float)
    return f


def with_index(frame: pd.DataFrame) -> pd.DataFrame:
    """Adds `tr_index` (total-return index, 1.0 at each security's first bar) and `day_ret` (its daily return)."""
    f = frame.sort_values(["security_id", "session_date"]).reset_index(drop=True)
    prev = f.groupby("security_id")["close"].shift(1)
    growth = (f["close"] * f["split_ratio"] + f["dividend_cash"]) / prev
    f["day_ret"] = growth - 1.0
    f["tr_index"] = growth.fillna(1.0).groupby(f["security_id"]).cumprod()
    return f


def availability_summary(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"n": 0}
    return {
        "n": len(frame),
        "first": str(frame["session_date"].min()),
        "last": str(frame["session_date"].max()),
        "securities": sorted(frame["security_id"].unique()),
    }
