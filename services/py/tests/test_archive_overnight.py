"""AC-89: scripts/archive_overnight.py on SYNTHETIC data (虚构): previous trade date, session_tag partitions, manifest,
idempotency, point-in-time refusal, Alpaca request shape without keys or network."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pytest

from sr.timeguard import LookaheadError
from tests.conftest import et

MON, TUE = date(2026, 12, 7), date(2026, 12, 8)


@pytest.fixture
def ao(load_script):  # type: ignore[no-untyped-def]
    return load_script("archive_overnight")


@pytest.fixture
def small(ao, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    base = ao.cfg()
    monkeypatch.setattr(ao, "cfg", lambda: {**base, "symbols": ["NVDA", "SMH"], "include_basket": None})


@pytest.mark.parametrize(
    "now,expected",
    [
        (et(TUE, "08:00"), MON),
        (et(MON, "08:00"), date(2026, 12, 4)),  # Monday morning -> Friday
        (et(date(2026, 12, 12), "08:00"), date(2026, 12, 11)),  # Saturday -> Friday
        (et(MON, "20:10"), date(2026, 12, 4)),  # Monday's window ended 20:00; inside the 16-minute delay
        (et(MON, "20:20"), MON),
    ],
)
def test_previous_trade_date(ao, now: datetime, expected: date) -> None:  # type: ignore[no-untyped-def]
    assert ao.previous_trade_date(now) == expected


def test_symbols_include_basket(ao) -> None:  # type: ignore[no-untyped-def]
    s = ao.symbols()
    assert s[:9] == ["NVDA", "AMD", "AVGO", "MU", "TSM", "MRVL", "SMH", "QQQ", "SPY"]
    assert {"QCOM", "KLAC", "INTC"} <= set(s) and len(s) == len(set(s))


def test_archive_partitions_by_session(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    m = ao.archive(MON, ao.FixtureProvider(), tmp_path, et(TUE, "08:00"))
    out = tmp_path / "2026-12-07"
    names = sorted(p.name for p in out.iterdir())
    assert "bars_1m.overnight.parquet" in names and "bars_1m.regular.parquet" in names
    assert (
        "quotes.overnight.parquet" in names and "quotes.regular.parquet" not in names
    )  # regular quotes not archived
    b = pd.read_parquet(out / "bars_1m.overnight.parquet")
    assert (
        set(b["session_tag"]) == {"overnight"}
        and set(b["trade_date"]) == {MON}
        and set(b["venue_scope"]) == {"sip_nms"}
    )
    assert b["ts"].min() == pd.Timestamp(et(date(2026, 12, 6), "21:00")).tz_convert(
        UTC
    )  # Sunday 21:00 belongs to Monday
    r = pd.read_parquet(out / "bars_1m.regular.parquet")
    assert r["ts"].min() == pd.Timestamp("2026-12-07T14:30:00Z") and r["ts"].max() == pd.Timestamp(
        "2026-12-07T20:59:00Z"
    )
    man = json.loads((out / "manifest.json").read_text())
    assert man["synthetic"] is True and man["regime"] == "nms_23x5" and man["warnings"] == []
    assert man["files"]["bars_1m.regular.parquet"]["rows_by_symbol"] == {"NVDA": 390, "SMH": 390}
    assert m["files"] == man["files"]
    # written once: a second run returns the manifest untouched
    again = ao.archive(MON, ao.FixtureProvider(), tmp_path, et(TUE, "09:00"))
    assert again["skipped"] is True and again["fetched_at"] == man["fetched_at"]


def test_legacy_trade_date_has_no_overnight(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    ao.archive(date(2026, 12, 4), ao.FixtureProvider(), tmp_path, et(MON, "08:00"))
    names = {p.name for p in (tmp_path / "2026-12-04").iterdir()}
    assert not any("overnight" in n for n in names) and "bars_1m.pre_market.parquet" in names
    assert json.loads((tmp_path / "2026-12-04" / "manifest.json").read_text())["regime"] == "legacy"


def test_refuses_unfinished_trade_date(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(LookaheadError):
        ao.archive(MON, ao.FixtureProvider(), tmp_path, et(MON, "20:10"))  # window ends 20:00, delay 16 min
    assert not (tmp_path / "2026-12-07").exists()


def test_rows_after_readable_time_are_an_error(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    class Leaky(ao.FixtureProvider):  # type: ignore[name-defined,misc]
        def bars_1m(self, syms, start, end):  # type: ignore[no-untyped-def]
            f = super().bars_1m(syms, start, end)
            return pd.concat([f, f.tail(1).assign(ts=pd.Timestamp("2026-12-08T13:00:00Z"))])

    with pytest.raises(LookaheadError, match="stamped after"):
        ao.archive(MON, Leaky(), tmp_path, et(TUE, "08:00"))


def test_alpaca_requests_and_mapping(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    calls: list[dict[str, Any]] = []
    on = pd.Timestamp(et(date(2026, 12, 6), "22:00")).tz_convert(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def http(url: str) -> dict[str, Any]:
        u = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        calls.append({"path": u.path, **q})
        if u.path.endswith("/bars"):
            if "page_token" not in q:
                return {"bars": {"NVDA": [{"t": on, "o": 1, "h": 1, "l": 1, "c": 1, "v": 5, "n": 1, "vw": 1}]},
                        "next_page_token": "p2"}  # fmt: skip
            return {"bars": {"SMH": [{"t": on, "o": 2, "h": 2, "l": 2, "c": 2, "v": 6, "n": 1, "vw": 2}]}}
        if q["symbols"] == "NVDA" and q["start"] <= on < q["end"]:
            return {"quotes": {"NVDA": [{"t": on, "bp": 1, "ap": 1.01, "bs": 1, "as": 1, "bx": "Q", "ax": "U", "c": ["R"], "z": "C"}]}}  # fmt: skip
        return {"quotes": {}}

    m = ao.archive(MON, ao.AlpacaProvider(http=http), tmp_path, et(TUE, "08:00"))
    bars = [c for c in calls if c["path"].endswith("/bars")]
    assert bars[0]["timeframe"] == "1Min" and bars[0]["feed"] == "sip" and bars[0]["adjustment"] == "raw"
    assert bars[0]["start"] == "2026-12-07T02:00:00Z" and bars[0]["end"] == "2026-12-08T01:00:00Z"
    assert bars[1]["page_token"] == "p2"
    quote_calls = [c for c in calls if c["path"].endswith("/quotes")]
    assert len(quote_calls) == 2 * 5 and {c["feed"] for c in quote_calls} == {
        "sip"
    }  # 2 symbols x 5 extended segments
    assert m["files"]["bars_1m.overnight.parquet"]["rows_by_symbol"] == {"NVDA": 1, "SMH": 1}
    q = pd.read_parquet(tmp_path / "2026-12-07" / "quotes.overnight.parquet")
    assert q.iloc[0][["bid", "ask", "bid_exchange", "conditions"]].tolist() == [1, 1.01, "Q", "R"]


def test_missing_keys_stop_without_fetching(ao, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(ao, "_env", lambda name: None)
    with pytest.raises(SystemExit, match="are not set"):
        ao.AlpacaProvider()


def test_no_overnight_data_warns(ao, small, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    class NoNight(ao.FixtureProvider):  # type: ignore[name-defined,misc]
        def bars_1m(self, syms, start, end):  # type: ignore[no-untyped-def]
            f = super().bars_1m(syms, start, end)
            return f[f["ts"] >= pd.Timestamp("2026-12-07T09:00:00Z")]

    m = ao.archive(MON, NoNight(), tmp_path, et(TUE, "08:00") + timedelta(hours=1))
    assert any("no overnight bars" in w for w in m["warnings"])
