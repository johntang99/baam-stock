"""Daily shadow line on free data (OQ-88): Alpaca daily bars, the daily job list, the worker jobs.
SYNTHETIC bars and filings (虚构); no network."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pytest

from sr.calendar import get_calendar
from sr.calendar.calendar import ET
from sr.config import load
from sr.horizon.bars import ingest_bars, load_bars
from sr.jobs.handlers import LiveContext, make_handlers
from sr.jobs.scheduler import enqueue_daily
from sr.jobs.worker import Worker
from sr.marketdata.providers.alpaca import SOURCE_ID, AlpacaDailyBars, update_daily_bars

D1, D2 = date(2026, 12, 1), date(2026, 12, 2)


def et(d: date, hm: str) -> datetime:
    h, m = (int(x) for x in hm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=ET).astimezone(UTC)


def bar(d: date, c: float, o: float | None = None) -> dict[str, object]:
    return {
        "t": f"{d.isoformat()}T05:00:00Z",
        "o": o or c,
        "h": c + 1,
        "l": c - 1,
        "c": c,
        "v": 1000,
        "n": 10,
        "vw": c,
    }


class FakeHttp:
    """Alpaca /v2/stocks/bars pages (synthetic prices) and /v1/corporate-actions (synthetic dividends); records every
    bars URL."""

    def __init__(
        self,
        bars: dict[str, list[dict[str, object]]],
        page: int = 0,
        divs: list[dict[str, object]] | None = None,
    ) -> None:
        self.bars, self.page, self.urls = bars, page, []  # type: ignore[var-annotated]
        self.divs, self.action_urls = divs or [], []  # type: ignore[var-annotated]

    def __call__(self, url: str) -> dict[str, object]:
        if "corporate-actions" in url:
            self.action_urls.append(url)
            return {"corporate_actions": {"cash_dividends": self.divs}, "next_page_token": None}
        self.urls.append(url)
        if self.page and "page_token" not in url:  # split the answer over two pages
            first = {s: b[:1] for s, b in self.bars.items()}
            return {"bars": first, "next_page_token": "p2"}
        if self.page:
            return {"bars": {s: b[1:] for s, b in self.bars.items()}, "next_page_token": None}
        return {"bars": self.bars, "next_page_token": None}


def test_bars_are_taken_only_after_the_close_settles() -> None:
    """Negative time test: a bar for a session that closed less than `min_after_close_min` ago (it could be
    partial) is never returned; received_at / available_at are the fetch time."""
    http = FakeHttp({"NVDA": [bar(D1, 100.0), bar(D2, 101.0)]}, page=1)
    early = AlpacaDailyBars(http, clock=lambda: et(D2, "16:10")).bars(["sec_nvda"], D1, D2)
    assert list(early["session_date"]) == [D1]
    now = et(D2, "16:21")
    f = AlpacaDailyBars(http, clock=lambda: now).bars(["sec_nvda"], D1, D2)
    assert list(f["session_date"]) == [D1, D2] and list(f["close"]) == [100.0, 101.0]
    assert (pd.to_datetime(f["available_at"], utc=True) == pd.Timestamp(now)).all()
    assert f["official_close_ts"].iloc[1] == get_calendar().session(D2).close_at
    ends = {parse_qs(urlparse(u).query)["end"][0] for u in http.urls}
    assert ends <= {"2026-12-02T20:54:00Z", "2026-12-02T21:05:00Z"}  # never the last 15 minutes (free plan)
    assert any("page_token=p2" in u for u in http.urls) and all(
        "feed=sip" in u and "adjustment=raw" in u for u in http.urls
    )


def test_unlisted_split_is_refused_listed_one_is_applied(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    http = FakeHttp({"NVDA": [bar(D1, 100.0), bar(D2, 50.2)], "AMD": [bar(D1, 20.0), bar(D2, 20.5)]})
    src = AlpacaDailyBars(http, clock=lambda: et(D2, "18:00"))
    f = src.bars(["sec_nvda", "sec_amd"], D1, D2)
    assert set(f["security_id"]) == {"sec_amd"} and list(src.refused) == ["NVDA"]  # never guessed
    splits = [
        *load("marketdata")["databento"]["splits"],
        {"symbol": "NVDA", "ex_date": D2, "ratio": 2, "status": "confirmed"},
    ]
    monkeypatch.setitem(load("marketdata")["databento"], "splits", splits)
    f = src.bars(["sec_nvda", "sec_amd"], D1, D2)
    nv = f[f["security_id"] == "sec_nvda"].set_index("session_date")
    assert nv.loc[D2, "split_ratio"] == 2.0 and nv.loc[D1, "split_ratio"] == 1.0 and not src.refused


def _history(conn) -> None:  # type: ignore[no-untyped-def]
    """Databento-sourced history for NVDA and AMD up to 12-01 (synthetic)."""
    rows = []
    for d in (date(2026, 11, 27), date(2026, 11, 30), D1):
        for sid, c in (("sec_nvda", 100.0), ("sec_amd", 20.0)):
            t = get_calendar().session(d).close_at
            rows.append({"security_id": sid, "session_date": d, "open": c, "high": None, "low": None, "close": c,
                         "official_close_ts": t, "volume": None, "split_ratio": 1.0, "dividend_cash": 0.0,
                         "received_at": t, "available_at": t + timedelta(minutes=15)})  # fmt: skip
    ingest_bars(conn, pd.DataFrame(rows), "src_databento")


def test_update_appends_after_the_history_and_never_rewrites_other_sources(conn) -> None:  # type: ignore[no-untyped-def]
    _history(conn)
    # Alpaca's opens differ from the official opening cross: the Databento sessions must stay as loaded
    http = FakeHttp(
        {
            "NVDA": [bar(d, 100.0, o=99.0) for d in (date(2026, 11, 27), date(2026, 11, 30), D1)]
            + [bar(D2, 102.0)]
        }
    )
    now = et(D2, "16:25")
    r = update_daily_bars(conn, AlpacaDailyBars(http, clock=lambda: now), ["sec_nvda", "sec_amd"], D2)
    assert r["counts"] == {"inserted": 1, "corrected": 0, "unchanged": 0, "dividends": 0}
    assert r["missing"] == ["sec_amd"]  # AMD's 12-02 bar not served yet -> the job retries
    got = conn.execute(
        "select security_id, session_date, source_id, bar_version from daily_bars order by 1, 2"
    ).fetchall()
    assert [(g["session_date"], g["source_id"]) for g in got if g["security_id"] == "sec_nvda"] == [
        (date(2026, 11, 27), "src_databento"), (date(2026, 11, 30), "src_databento"), (D1, "src_databento"), (D2, SOURCE_ID)]  # fmt: skip
    assert all(g["bar_version"] == 1 for g in got)
    # the new bar is invisible before it was fetched (point in time)
    assert D2 not in set(load_bars(conn, ["sec_nvda"], D1, D2, now - timedelta(seconds=1))["session_date"])
    assert D2 in set(load_bars(conn, ["sec_nvda"], D1, D2, now)["session_date"])
    # a vendor correction of its own bar becomes version 2; a re-run with the same data changes nothing
    http.bars["NVDA"][-1] = bar(D2, 102.5)
    r2 = update_daily_bars(
        conn, AlpacaDailyBars(http, clock=lambda: now + timedelta(hours=1)), ["sec_nvda"], D2
    )
    assert r2["counts"]["corrected"] == 1 and r2["missing"] == []
    r3 = update_daily_bars(
        conn, AlpacaDailyBars(http, clock=lambda: now + timedelta(hours=2)), ["sec_nvda"], D2
    )
    assert r3["counts"] == {"inserted": 0, "corrected": 0, "unchanged": 1, "dividends": 0}


def test_daily_jobs_queue_data_jobs_and_horizon_only_when_a_person_enabled_it(conn, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setitem(
        load("horizon"), "enabled", False
    )  # the switch off (a person turned it on 2026-12-02)
    out = enqueue_daily(conn, D2)
    jobs = {
        r["t"]: r["run_after"]
        for r in conn.execute("select job_type::text t, run_after from jobs").fetchall()
    }
    assert set(jobs) == {"fundamentals_sync", "bars_daily", "filings_sync"} and len(out) == 3
    close = get_calendar().session(D2).close_at
    assert jobs["bars_daily"] == close + timedelta(minutes=20) and jobs["filings_sync"] == close + timedelta(
        minutes=25
    )
    assert all(not made for _, made in enqueue_daily(conn, D2))  # idempotent
    assert enqueue_daily(conn, date(2026, 12, 25)) == []  # market holiday
    monkeypatch.setitem(load("horizon"), "enabled", True)  # a person turned it on (test only)
    enqueue_daily(conn, D2)
    t = {r["t"] for r in conn.execute("select job_type::text t from jobs").fetchall()}
    assert {"horizon_publish", "horizon_settle"} <= t


class FakeVix:
    """A VixDaily stand-in that serves no rows and reports nothing missing."""

    def __init__(self, missing: bool = False) -> None:
        self.missing = missing


def _no_vix(monkeypatch, missing: bool = False) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        "sr.marketdata.providers.cboe.update_vix",
        lambda conn, src, end, backfill_from=None: {"counts": {}, "last": None, "missing_prev": missing},
    )


class FakeTransport:
    """EDGAR JSON (fictional CIK and accession)."""

    def __init__(self) -> None:
        sub = {"filings": {"recent": {"accessionNumber": ["0001-26-000009"], "form": ["8-K"], "items": ["2.02"],
                                      "acceptanceDateTime": ["2026-12-02T21:10:00.000Z"]}, "files": []}}  # fmt: skip
        self.pages = {
            "company_tickers.json": {"0": {"ticker": "NVDA", "cik_str": 9999001}},
            "CIK0009999001.json": sub,
        }

    def get(self, url: str) -> bytes:
        return json.dumps(self.pages[url.rsplit("/", 1)[-1]]).encode()

    def meta(self, url: str) -> dict[str, str]:
        return {}


def test_worker_runs_the_data_jobs_and_retries_a_missing_bar(conn, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setitem(
        load("evidence")["filing_calendar"], "path", str(tmp_path / "filing_calendar.parquet")
    )
    monkeypatch.setitem(load("jobs")["daily_data"], "bar_symbols", ["NVDA", "AMD"])
    monkeypatch.setitem(load("jobs")["daily_data"], "forecast_securities", [])
    monkeypatch.setattr("sr.evidence.filings.default_tickers", lambda: ["NVDA"])
    _no_vix(monkeypatch)
    _history(conn)
    now = et(D2, "16:30")
    http = FakeHttp({"NVDA": [bar(D2, 102.0)]})  # AMD missing
    lc = LiveContext(store=None, prev_close={}, clock=lambda: now, fva=False,
                     daily_bars=AlpacaDailyBars(http, clock=lambda: now), sec_transport=FakeTransport(), vix=FakeVix())  # fmt: skip
    enqueue_daily(conn, D2)
    w = Worker(conn, make_handlers(lc), clock=lambda: now, worker_id="t")
    st = {r.job_type: r.status for r in w.drain()}
    assert st["filings_sync"] == "succeeded" and st["fundamentals_sync"] == "succeeded"
    assert st["bars_daily"] == "retry_wait"
    cal = pd.read_parquet(tmp_path / "filing_calendar.parquet")
    assert list(cal["category"]) == ["earnings"]
    http.bars["AMD"] = [bar(D2, 21.0)]
    later = now + timedelta(minutes=5)
    w.clock = lambda: later
    lc.daily_bars = AlpacaDailyBars(http, clock=lambda: later)
    assert [r.status for r in w.drain()] == ["succeeded"]


@pytest.mark.parametrize("hm", ["16:00", "16:19"])
def test_no_bar_for_the_session_before_the_settle_time(hm: str) -> None:
    http = FakeHttp({"NVDA": [bar(D2, 101.0)]})
    assert AlpacaDailyBars(http, clock=lambda: et(D2, hm)).bars(["sec_nvda"], D2, D2).empty


# ---------------------------------------------------------------- OQ-92: batch3 history backfill (synthetic)
def test_backfill_adds_only_missing_sessions_and_nothing_after_the_clock(conn) -> None:  # type: ignore[no-untyped-def]
    """A security added later gets its history from Alpaca; stored sessions (any source) are never replaced, and a
    session whose bar has not settled at the clock is not taken (negative time test)."""
    from sr.marketdata.providers.alpaca import backfill_daily_bars

    _history(conn)  # NVDA / AMD Databento bars to 12-01
    days = (date(2026, 11, 27), date(2026, 11, 30), D1, D2)
    http = FakeHttp({"NVDA": [bar(d, 100.0, o=99.0) for d in days], "AAPL": [bar(d, 200.0) for d in days]})
    r = backfill_daily_bars(
        conn, AlpacaDailyBars(http, clock=lambda: et(D2, "16:10")), ["sec_aapl", "sec_nvda"], days[0], D2
    )
    assert r["per_security"]["sec_aapl"] == {"sessions": 3, "from": "2026-11-27", "to": "2026-12-01"}
    assert "sec_nvda" not in r["per_security"]  # its Databento sessions stay; D2 has not settled at 16:10
    got = conn.execute(
        "select security_id, max(session_date) d, min(source_id) s from daily_bars group by 1"
    ).fetchall()
    assert {g["security_id"]: (g["d"], g["s"]) for g in got} == {
        "sec_aapl": (D1, SOURCE_ID), "sec_nvda": (D1, "src_databento"), "sec_amd": (D1, "src_databento")}  # fmt: skip
