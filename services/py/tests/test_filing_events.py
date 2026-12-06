"""SEC filing calendar and evf-0.2 typed event timing (OQ-86, OQ-25). SYNTHETIC filings (虚构); no network."""

from __future__ import annotations

import json
from datetime import date

import pandas as pd

from sr.evidence.filings import category, event_times_from_calendar, fetch_calendar
from sr.features.event_feats import add_typed_event_features, peers_of

ET = "America/New_York"


def ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz=ET).tz_convert("UTC")


class FakeTransport:
    """Hands back hand-made EDGAR JSON (fictional CIKs and accessions)."""

    def __init__(self, pages: dict[str, object]) -> None:
        self.pages, self.calls = pages, []  # type: ignore[var-annotated]

    def get(self, url: str) -> bytes:
        self.calls.append(url)
        return json.dumps(self.pages[url.rsplit("/", 1)[-1]]).encode()

    def meta(self, url: str) -> dict[str, str]:
        return {}


def block(rows: list[tuple[str, str, str, str]]) -> dict[str, list[str]]:
    """(accession, form, items, acceptanceDateTime)"""
    return {"accessionNumber": [r[0] for r in rows], "form": [r[1] for r in rows],
            "items": [r[2] for r in rows], "acceptanceDateTime": [r[3] for r in rows]}  # fmt: skip


def test_categories() -> None:
    assert category("8-K", "2.02,9.01") == "earnings"
    assert category("8-K", "5.02") == "filing_other" and category("6-K", "") == "filing_other"
    assert category("10-Q", "") == "periodic_report" and category("4", "") is None


def test_calendar_reads_recent_and_older_pages_as_utc() -> None:
    tr = FakeTransport({
        "company_tickers.json": {"0": {"ticker": "NVDA", "cik_str": 9999001}},
        "CIK0009999001.json": {"filings": {
            "recent": block([("0001-26-000001", "8-K", "2.02,9.01", "2026-11-18T21:20:51.000Z"),
                             ("0001-26-000002", "4", "", "2026-11-19T22:00:00.000Z")]),
            "files": [{"name": "CIK0009999001-submissions-001.json", "filingTo": "2019-12-31"}]}},
        "CIK0009999001-submissions-001.json": block([("0001-18-000001", "10-Q", "", "2018-05-24T20:05:00.000Z")]),
    })  # fmt: skip
    f = fetch_calendar(tr, ["NVDA"], "2017-01-01")
    assert list(f["category"]) == ["periodic_report", "earnings"]  # the Form 4 is not an event here
    e = f[f["category"] == "earnings"].iloc[0]
    assert e["accepted_at"] == pd.Timestamp("2026-11-18 21:20:51", tz="UTC")  # 16:20 ET: the 'Z' is real UTC
    assert e["known_at"] - e["accepted_at"] == pd.Timedelta(seconds=60)


def _rows(sec: str, times_et: list[str], gap: float = 2.0) -> pd.DataFrame:
    t = [ts(x) for x in times_et]
    return pd.DataFrame({"security_id": sec, "sample_ts": t, "session_date": [x.tz_convert(ET).date() for x in t],
                         "f_overnight_gap_pct": gap})  # fmt: skip


def _cal(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    """(ticker, known ET, category)"""
    return pd.DataFrame({"security_id": [f"sec_{r[0].lower()}" for r in rows], "accession": [f"a{i}" for i in range(len(rows))],
                         "known_at": [ts(r[1]) for r in rows], "category": [r[2] for r in rows]})  # fmt: skip


def test_typed_features_are_point_in_time() -> None:
    # NVDA releases Tue 2026-11-17 16:21 ET (after the close): Wed is its first session
    cal = _cal([("NVDA", "2026-11-17 16:21", "earnings"), ("AMD", "2026-11-18 07:00", "earnings"),
                ("NVDA", "2026-11-18 12:00", "filing_other")])  # fmt: skip
    times = event_times_from_calendar(cal)
    f = _rows("sec_nvda", ["2026-11-17 15:00", "2026-11-18 10:00", "2026-11-18 13:00", "2026-11-19 10:00",
                           "2026-11-23 10:00"])  # fmt: skip
    o = add_typed_event_features(f, times).set_index("sample_ts")
    tue, wed, wed_pm, thu, mon = (ts(x) for x in ("2026-11-17 15:00", "2026-11-18 10:00", "2026-11-18 13:00",
                                                  "2026-11-19 10:00", "2026-11-23 10:00"))  # fmt: skip
    assert (
        o.loc[tue, "f_event_earn_first_session"] == 0 and o.loc[tue, "f_event_earn_recent_3s"] == 0
    )  # not yet known
    assert o.loc[wed, "f_event_earn_first_session"] == 1 and o.loc[wed, "f_event_earn_gap"] == 2.0
    assert o.loc[thu, "f_event_earn_first_session"] == 0 and o.loc[thu, "f_event_earn_recent_3s"] == 1
    assert o.loc[mon, "f_event_earn_recent_3s"] == 0  # Tue's close is more than 3 sessions back on Monday
    assert (
        o.loc[wed, "f_event_peer_earn_first_session"] == 1
    )  # AMD (a basket peer) released pre-open Wednesday
    assert (
        o.loc[wed, "f_event_other_24h"] == 0 and o.loc[wed_pm, "f_event_other_24h"] == 1
    )  # known only at 12:00
    assert o.loc[tue, "f_event_earn_gap"] == 0.0


def test_peers_exclude_the_security_itself_and_db_times_without_category() -> None:
    assert "sec_nvda" not in peers_of("sec_nvda") and "sec_amd" in peers_of("sec_nvda")
    times = pd.DataFrame(
        {"security_id": ["sec_nvda"], "event_id": ["e1"], "known_at": [ts("2026-11-18 08:00")]}
    )
    o = add_typed_event_features(_rows("sec_nvda", ["2026-11-18 10:00"]), times)
    assert o["f_event_earn_first_session"].iloc[0] == 0 and o["f_event_other_24h"].iloc[0] == 1
    assert date(2026, 11, 18) in set(o["session_date"])


def test_live_inputs_read_the_calendar_for_peers_and_never_the_future(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sr.evidence.filings as fl
    from sr.forecast.run import direction_inputs

    cal = _cal([("AMD", "2026-11-18 07:00", "earnings"), ("NVDA", "2026-11-18 16:20", "earnings")])
    p = tmp_path / "cal.parquet"
    cal.to_parquet(p)
    monkeypatch.setattr(fl, "calendar_path", lambda: p)
    row = pd.DataFrame({"f_overnight_gap_pct": [1.0]})
    feats = ["event_earn_first_session", "event_peer_earn_first_session"]
    x = direction_inputs(None, row, "sec_nvda", ts("2026-11-18 10:00").to_pydatetime(), feats)  # type: ignore[arg-type]
    assert x["f_event_peer_earn_first_session"].iloc[0] == 1  # AMD's pre-open release, read for a peer
    assert x["f_event_earn_first_session"].iloc[0] == 0  # NVDA's own release at 16:20 is still in the future
    monkeypatch.setattr(fl, "calendar_path", lambda: tmp_path / "missing.parquet")
    import pytest

    with pytest.raises(FileNotFoundError):
        direction_inputs(None, row, "sec_nvda", ts("2026-11-18 10:00").to_pydatetime(), feats)  # type: ignore[arg-type]


# ---------------------------------------------------------------- hz-0.2 daily earnings inputs (OQ-87)
def test_daily_earnings_inputs_are_known_by_the_1630_forecast() -> None:
    from sr.horizon.features import earnings_features, names

    days = pd.Index([date(2026, 11, d) for d in (16, 17, 18, 19, 20)])  # Mon-Fri, regular sessions
    rel = pd.Series([0.1, 0.2, 5.0, -0.3, 0.4], index=days)  # Wed 11-18 is the reaction day (+5 pp)
    cal = _cal(
        [
            ("NVDA", "2026-11-17 16:21", "earnings"),  # Tue after the close, before the 16:30 forecast
            ("AMD", "2026-11-19 16:45", "earnings"),
        ]
    )  # Thu after the 16:30 forecast
    f = earnings_features(days, rel, "sec_nvda", event_times_from_calendar(cal))
    mon, tue, wed, thu, fri = days
    assert (
        f.loc[mon, "f_earn_tonight"] == 0 and f.loc[mon, "f_earn_sessions_since"] == 60
    )  # nothing known yet
    assert (
        f.loc[tue, "f_earn_tonight"] == 1 and f.loc[tue, "f_earn_reaction_pp"] == 0
    )  # reaction not traded yet
    assert f.loc[wed, "f_earn_reaction_pp"] == 5.0 and f.loc[wed, "f_earn_sessions_since"] == 0
    assert f.loc[fri, "f_earn_reaction_pp"] == 5.0 and f.loc[fri, "f_earn_sessions_since"] == 2
    assert (
        f.loc[thu, "f_peer_earn_5s"] == 0 and f.loc[fri, "f_peer_earn_5s"] == 1
    )  # AMD known only after Thu 16:30
    assert "earn_reaction_pp" in names("hz-0.2") and "event_count_5d" not in names("hz-0.2")
    assert names() == names("hz-0.1") and "earn_tonight" not in names()


def test_batch3_peers_come_from_the_megacap_basket() -> None:
    """OQ-92: AAPL / AMZN / TSLA read megacap_peer_v1; the pilots keep semis_peer_v1 (NVDA is in both lists)."""
    from sr.evidence.filings import default_tickers
    from sr.features.event_feats import peer_basket_of

    assert peer_basket_of("sec_aapl") == "megacap_peer_v1" and peer_basket_of("sec_nvda") == "semis_peer_v1"
    assert peers_of("sec_tsla") == ["sec_aapl", "sec_msft", "sec_amzn", "sec_googl", "sec_meta", "sec_nvda"]
    assert "sec_amd" in peers_of("sec_nvda") and "sec_aapl" not in peers_of("sec_nvda")
    assert {"AAPL", "AMZN", "TSLA", "MSFT", "GOOGL", "META", "SPCX", "TSM", "MRVL"} <= set(default_tickers())
    # OQ-94: SPCX is outside the list, so its peers are all seven
    assert peer_basket_of("sec_spcx") == "megacap_peer_v1" and len(peers_of("sec_spcx")) == 7


# ---------------------------------------------------------------- expected earnings window (OQ-99)
def test_expected_earnings_window_uses_only_releases_known_by_the_forecast() -> None:
    """Synthetic (虚构) release dates. The next release is guessed from releases known at D 16:30 ET."""
    from sr.horizon.features import expected_earnings_features, expected_release, releases_known

    rows = [("NVDA", d, "earnings") for d in ("2025-11-19 16:20", "2026-02-25 16:20", "2026-05-20 16:20",
                                             "2026-08-26 16:20", "2026-08-27 08:00")]  # last = same quarter  # fmt: skip
    times = event_times_from_calendar(_cal(rows))
    fri, oct30 = date(2026, 11, 13), date(2026, 10, 30)
    known = releases_known(times, "sec_nvda", ts("2026-11-13 16:30"), 20)
    assert len(known) == 4  # the 08-27 re-filing is dropped
    assert expected_release(known, ts("2026-11-13 16:30")).date() == date(2026, 11, 18)  # 2025-11-19 + 364 d
    assert expected_release(known[:2], ts("2026-03-01 16:30")).date() == date(
        2026, 5, 27
    )  # fewer than 4: + 91 d
    f5 = expected_earnings_features(pd.Index([fri, oct30]), "sec_nvda", times, 5)
    assert f5.loc[fri, "f_earn_exp_in_window"] == 1 and f5.loc[fri, "f_earn_exp_days"] == 5
    assert f5.loc[oct30, "f_earn_exp_in_window"] == 0  # window 11-02 -> 11-09 ends before 11-14
    # negative: a release known only AFTER Fri 16:30 (17:00 ET) changes nothing for Friday's forecast
    later = event_times_from_calendar(_cal([*rows, ("NVDA", "2026-11-13 17:00", "earnings")]))
    assert releases_known(later, "sec_nvda", ts("2026-11-13 16:30"), 20) == known
    pd.testing.assert_frame_equal(
        expected_earnings_features(pd.Index([fri]), "sec_nvda", later, 5), f5.loc[[fri]]
    )
    # no release known: no flag, capped distance
    none = expected_earnings_features(pd.Index([fri]), "sec_amd", times, 5)
    assert none.loc[fri, "f_earn_exp_in_window"] == 0 and none.loc[fri, "f_earn_exp_days"] == 120
