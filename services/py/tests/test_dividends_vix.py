"""Dividends from Alpaca's corporate actions and the Cboe VIX (OQ-89). SYNTHETIC prices, dividends and VIX values (虚构);
no network."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from sr.calendar import get_calendar
from sr.calendar.calendar import ET
from sr.horizon.bars import ingest_bars, load_bars, with_index
from sr.horizon.features import names, publish_at, vix_features
from sr.marketdata.providers.alpaca import AlpacaDailyBars, apply_dividends, update_daily_bars
from sr.marketdata.providers.cboe import VixDaily, update_vix

D0, D1, D2 = date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)


def et(d: date, hm: str) -> datetime:
    h, m = (int(x) for x in hm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=ET).astimezone(UTC)


def bar(d: date, c: float) -> dict[str, object]:
    return {"t": f"{d.isoformat()}T05:00:00Z", "o": c, "h": c + 1, "l": c - 1, "c": c, "v": 1000}


class FakeAlpaca:
    def __init__(self, bars: dict[str, list[dict[str, object]]], divs: list[dict[str, object]]) -> None:
        self.bars, self.divs = bars, divs

    def __call__(self, url: str) -> dict[str, object]:
        if "corporate-actions" in url:
            return {"corporate_actions": {"cash_dividends": self.divs}, "next_page_token": None}
        return {"bars": self.bars, "next_page_token": None}


def div(sym: str, ex: date, rate: float, special: bool = False) -> dict[str, object]:
    return {"symbol": sym, "ex_date": ex.isoformat(), "rate": rate, "special": special, "foreign": False}


def _history(conn) -> None:  # type: ignore[no-untyped-def]
    rows = []
    for d in (D0, D1):
        t = get_calendar().session(d).close_at
        rows.append({"security_id": "sec_avgo", "session_date": d, "open": 100.0, "high": None, "low": None,
                     "close": 100.0, "official_close_ts": t, "volume": None, "split_ratio": 1.0, "dividend_cash": 0.0,
                     "received_at": t, "available_at": t + timedelta(minutes=15)})  # fmt: skip
    ingest_bars(conn, pd.DataFrame(rows), "src_databento")


def test_dividends_on_alpaca_bars_and_on_the_stored_history(conn) -> None:  # type: ignore[no-untyped-def]
    _history(conn)
    http = FakeAlpaca(
        {"AVGO": [bar(D2, 99.0)]}, [div("AVGO", D1, 0.65), div("AVGO", D2, 0.10), div("AVGO", D2, 0.05, True)]
    )
    now = et(D2, "16:25")
    r = update_daily_bars(conn, AlpacaDailyBars(http, clock=lambda: now), ["sec_avgo"], D2)
    assert r["counts"]["inserted"] == 1 and r["counts"]["dividends"] == 1
    got = {
        (x["session_date"], x["bar_version"]): dict(x)
        for x in conn.execute("select * from daily_bars where security_id = 'sec_avgo'").fetchall()
    }
    assert float(got[(D2, 1)]["dividend_cash"]) == pytest.approx(
        0.15
    )  # regular + special on the same ex-date
    v2 = got[(D1, 2)]  # the Databento bar gets a new version: prices, source and times unchanged
    assert float(v2["dividend_cash"]) == 0.65 and v2["source_id"] == "src_databento"
    assert v2["available_at"] == got[(D1, 1)]["available_at"] and float(v2["close"]) == 100.0
    again = apply_dividends(conn, AlpacaDailyBars(http, clock=lambda: now), ["sec_avgo"], D0, D2)
    assert again["corrected"] == 0 and again["unchanged"] == 2  # idempotent
    f = with_index(load_bars(conn, ["sec_avgo"], D0, D2, now))
    assert f.set_index("session_date").loc[D1, "day_ret"] == pytest.approx(
        0.0065
    )  # total return counts the cash


def test_a_dividend_without_a_stored_bar_waits_for_the_bar(conn) -> None:  # type: ignore[no-untyped-def]
    http = FakeAlpaca({}, [div("AVGO", D1, 0.65)])
    r = apply_dividends(conn, AlpacaDailyBars(http), ["sec_avgo"], D0, D2)
    assert r == {"corrected": 0, "unchanged": 0, "no_bar": 1, "n": 1}


CSV = b"""DATE,OPEN,HIGH,LOW,CLOSE
11/25/2026,20.0,21.0,19.0,20.5
11/26/2026,20.5,20.5,20.5,20.5
11/27/2026,20.4,22.0,20.0,21.0
11/30/2026,21.0,23.0,20.5,22.0
12/01/2026,22.0,22.5,18.0,19.0
12/02/2026,19.0,19.5,18.5,19.2
"""


def test_vix_backfill_is_available_from_the_next_open_and_updates_from_the_fetch(conn) -> None:  # type: ignore[no-untyped-def]
    now = et(D2, "16:20")  # 12-02 settled at 16:15
    src = VixDaily(lambda url: CSV, clock=lambda: now)
    r = update_vix(conn, src, D2, backfill_from=date(2026, 11, 20))
    rows = {
        x["session_date"]: dict(x)
        for x in conn.execute("select * from daily_bars where security_id = 'sec_vix'").fetchall()
    }
    assert date(2026, 11, 26) not in rows  # Thanksgiving: not an equity session
    assert rows[D1]["available_at"] == get_calendar().session(D2).open_at  # the next session's open
    assert rows[D1]["official_close_ts"] == get_calendar().session(D1).close_at + timedelta(minutes=15)
    assert (
        rows[D2]["available_at"] == now
    )  # the next open is in the future: never later than the fetch itself
    assert r["missing_prev"] is False
    early = VixDaily(lambda url: CSV, clock=lambda: et(D2, "16:10")).bars(D2, D2)
    assert early.empty  # not settled yet
    later = et(D2, "18:00")
    r2 = update_vix(conn, VixDaily(lambda url: CSV, clock=lambda: later), D2)
    assert (
        r2["counts"]["inserted"] == 0 and r2["counts"]["corrected"] == 0
    )  # stored sessions are never re-timed


def test_vix_missing_before_the_session_is_reported(conn) -> None:  # type: ignore[no-untyped-def]
    short = b"DATE,OPEN,HIGH,LOW,CLOSE\n11/27/2026,20.4,22.0,20.0,21.0\n"
    r = update_vix(conn, VixDaily(lambda url: short, clock=lambda: et(D2, "16:20")), D2)
    assert r["missing_prev"] is True and r["last"] == "2026-11-27"


def _vix_frame(avail_shift: timedelta = timedelta(0)) -> pd.DataFrame:
    days = [s.session_date for s in get_calendar().open_sessions(date(2026, 11, 1), date(2026, 12, 2))]
    return pd.DataFrame({"session_date": days, "close": [10.0 + i for i in range(len(days))],
                         "available_at": [get_calendar().session(d).close_at + timedelta(minutes=20) + avail_shift
                                          for d in days]})  # fmt: skip


def test_vix_features_use_only_earlier_sessions_known_at_publish_time() -> None:
    """Negative time test: D's own VIX (known at 16:20, before the 16:30 forecast) is never used, nor a value whose
    available_at is after the publish time."""
    v = _vix_frame()
    f = vix_features(pd.Index([D2]), v)
    i = list(v["session_date"]).index(D1)
    assert f.loc[D2, "f_vix_level"] == v["close"].iloc[i]  # D1's close, not D2's
    assert f.loc[D2, "f_vix_chg_5d"] == pytest.approx(5.0)
    late = _vix_frame(
        avail_shift=timedelta(days=1, minutes=15)
    )  # every value posted a day late (16:35 next day)
    g = vix_features(pd.Index([D2]), late)
    assert g.loc[D2, "f_vix_level"] == v["close"].iloc[i - 1]  # D1's value was not known yet
    assert pd.Timestamp(late["available_at"].iloc[i]) > pd.Timestamp(publish_at(D2))


def test_stale_vix_counts_as_missing() -> None:
    v = _vix_frame()
    v = v[v["session_date"] <= date(2026, 11, 24)]
    f = vix_features(pd.Index([D2]), v)
    assert np.isnan(f.loc[D2, "f_vix_level"]) and np.isnan(f.loc[D2, "f_vix_chg_5d"])
    assert vix_features(pd.Index([D2]), v.iloc[:0]).isna().all().all()


def test_hz03_feature_set() -> None:
    n = names("hz-0.3")
    assert n == [*names("hz-0.2"), "vix_level", "vix_chg_5d"]
