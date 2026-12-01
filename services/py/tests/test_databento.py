"""Databento adapter (D-13, OQ-78). No network, no key, no money: every frame and client here is hand-made and
SYNTHETIC (虚构); it only mimics the shape of Databento's records."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from sr.horizon.bars import ingest_bars, load_bars, with_index
from sr.marketdata.providers import databento as dbx
from sr.timeguard import LookaheadError

D = date(2026, 12, 1)  # a regular session: 14:30-21:00 UTC


def T(hms: str, d: date = D) -> pd.Timestamp:
    return pd.Timestamp(f"{d.isoformat()} {hms}", tz="UTC")


def bbo(rows: list[tuple[str, str, str, float, float]]) -> pd.DataFrame:
    """(symbol, ts_recv, ts_event, bid, ask)"""
    return pd.DataFrame([{"symbol": s, "ts_recv": T(r), "ts_event": T(e), "bid_px_00": b, "ask_px_00": a,
                          "price": (a + b) / 2} for s, r, e, b, a in rows])  # fmt: skip


def stats(rows: list[tuple[str, date, int, float, str, str]]) -> pd.DataFrame:
    """(symbol, session, stat_type, price, ts_event hms, ts_recv hms)"""
    return pd.DataFrame([{"symbol": s, "stat_type": k, "price": p, "ts_event": T(e, d), "ts_recv": T(r, d)}
                         for s, d, k, p, e, r in rows])  # fmt: skip


# --------------------------------------------------------------------------- fetch: free estimate, capped spend
class FakeClient:
    def __init__(self, usd: float) -> None:
        self.calls: list[str] = []
        self.metadata = SimpleNamespace(get_cost=lambda **k: usd, get_billable_size=lambda **k: 1000)
        self.timeseries = SimpleNamespace(get_range=self._get)

    def _get(self, **k: Any) -> None:
        self.calls.append(k["schema"])
        Path(k["path"]).write_bytes(b"x")


def test_plan_routes_closes_to_the_listing_exchange() -> None:
    reqs = dbx.plan("closes", ["NVDA", "TSM", "SPY"], date(2026, 11, 2), date(2026, 11, 3))
    by = {r.dataset: r.symbols for r in reqs}
    assert by == {"XNAS.ITCH": ("NVDA",), "XNYS.PILLAR": ("TSM",), "ARCX.PILLAR": ("SPY",)}
    assert all(r.end == "2026-11-04" for r in reqs)  # end is exclusive
    with pytest.raises(ValueError):
        dbx.plan("options", ["NVDA"], D, D)


def test_fetch_refuses_above_cap_and_without_yes(tmp_path: Path) -> None:
    reqs = dbx.plan("quotes", ["NVDA"], D, D)
    over = FakeClient(usd=5.0)
    r = dbx.fetch(over, reqs, max_usd=2.0, yes=True, out=tmp_path)
    assert "above the approved cap" in r["refused"] and over.calls == []
    ok = FakeClient(usd=0.5)
    r = dbx.fetch(ok, reqs, max_usd=2.0, yes=False, out=tmp_path)
    assert "--yes" in r["refused"] and ok.calls == []
    r = dbx.fetch(ok, reqs, max_usd=2.0, yes=True, out=tmp_path)
    assert "refused" not in r and ok.calls == ["cbbo-1s"]
    man = [json.loads(x) for x in (tmp_path / "raw/manifest.jsonl").read_text().splitlines()]
    assert man[0]["dataset"] == "XNAS.BASIC" and man[0]["usd"] == 0.5


# --------------------------------------------------------------------------- 1-second layer
def test_layer_uses_only_records_received_by_each_second_and_marks_halts() -> None:
    raw = bbo([
        ("NVDA", "14:29:59", "14:29:58.9", 100.0, 100.02),
        ("NVDA", "14:30:01.500", "14:30:01.4", 101.0, 101.02),  # received after 14:30:01 → first used at 14:30:02
        ("NVDA", "13:00:00", "12:59:59", 90.0, 90.1),  # pre-market: not in the layer's grid
    ])  # fmt: skip
    halts = {"NVDA": [(T("14:30:03"), T("14:30:05"), False)]}
    f = dbx.layer_from_bbo(raw, halts).set_index("ts")
    assert f.index.min() == T("14:30:00") and f.index.max() == T("21:00:00")
    assert f.loc[T("14:30:01"), "bid"] == 100.0 and f.loc[T("14:30:02"), "bid"] == 101.0
    assert f.loc[T("14:30:02"), "received_at"] <= T("14:30:02")
    assert (
        f.loc[T("14:30:03"), "halted"]
        and f.loc[T("14:30:04"), "halted"]
        and not f.loc[T("14:30:05"), "halted"]
    )
    assert f.loc[T("14:30:00"), "security_id"] == "sec_nvda"


def test_quote_days_stream_per_session_and_are_incremental(tmp_path: Path) -> None:
    d2 = date(2026, 12, 2)
    a = bbo([("NVDA", "14:30:00", "14:29:59", 100.0, 100.02)])
    b = pd.concat([bbo([("NVDA", "15:00:00", "14:59:59", 101.0, 101.02)]),
                   bbo([("NVDA", "14:30:00", "14:29:59", 102.0, 102.02)]).assign(ts_recv=T("14:30:00", d2), ts_event=T("14:29:59", d2))])  # fmt: skip
    sat = bbo([("NVDA", "15:00:00", "14:59:59", 1.0, 1.01)]).assign(ts_recv=T("15:00:00", date(2026, 12, 5)))
    files = {
        Path("m1"): [a, b.iloc[:1]],
        Path("m2"): [b.iloc[1:], sat],
        Path("sample"): [b.iloc[:1]],
    }  # 12-01 spans files
    out = tmp_path / "q"
    r = dbx.build_quote_days(list(files), {}, out, chunks=lambda f: iter(files[f]))
    assert (
        r["built"] == 2
        and r["skipped"] == 1
        and sorted(p.stem for p in out.glob("*.parquet")) == ["2026-12-01", "2026-12-02"]
    )
    day1 = pd.read_parquet(out / "2026-12-01.parquet").set_index("ts")
    assert day1.loc[T("14:59:59"), "bid"] == 100.0 and day1.loc[T("15:00:00"), "bid"] == 101.0
    again = dbx.build_quote_days(list(files), {}, out, chunks=lambda f: iter(files[f]))
    assert (
        again["built"] == 0 and again["skipped"] >= 2
    )  # built sessions are never rewritten (the sample overlap too)


def test_halts_from_status() -> None:
    st = pd.DataFrame([
        {"symbol": "AMD", "ts_recv": T("15:00:00"), "is_trading": "N", "reason": 50},
        {"symbol": "AMD", "ts_recv": T("15:05:00"), "is_trading": "Y", "reason": 0},
        {"symbol": "MU", "ts_recv": T("16:00:00"), "is_trading": "N", "reason": 0},
    ])  # fmt: skip
    h = dbx.halts_from_status(st)
    assert h["AMD"] == [(T("15:00:00"), T("15:05:00"), True)]  # LULD pause
    assert h["MU"][0][0] == T("16:00:00") and h["MU"][0][2] is False  # still halted at the end


# --------------------------------------------------------------------------- closes, splits, daily bars
def test_closes_take_the_latest_correction_and_session_from_exchange_time() -> None:
    s = stats([
        ("NVDA", D, 1, 99.0, "14:30:00.2", "14:30:00.3"),
        ("NVDA", D, 11, 100.0, "21:00:00.4", "21:00:00.5"),
        ("NVDA", D, 11, 100.5, "21:00:00.4", "21:02:00"),  # the exchange corrects its close
    ])  # fmt: skip
    c = dbx.closes_from_statistics(s)
    assert len(c) == 1
    r = c.iloc[0]
    assert (r["session_date"], r["open"], r["close"]) == (D, 99.0, 100.5) and r["received_at"] == T(
        "21:02:00"
    )


def _closes(sym: str, prices: list[float], start: date = date(2024, 6, 3)) -> pd.DataFrame:
    sess = pd.bdate_range(start, periods=len(prices))
    rows = [(sym, d.date(), 11, p, "20:00:00.5", "20:00:01") for d, p in zip(sess, prices, strict=True)]
    return dbx.closes_from_statistics(stats(rows))


def test_split_candidates_flag_every_large_jump() -> None:
    nv = _closes("NVDA", [1200.0, 1210.0, 121.5, 122.0, 40.0])  # 10:1 on 06-05, then an unexplained ÷3.05
    cands = {(c["ex_date"], c["whole"]) for c in dbx.split_candidates(nv)}
    assert cands == {(date(2024, 6, 5), True), (date(2024, 6, 7), True)}
    odd = _closes("ABC", [100.0, 29.0])  # ≈ 3.45: not a whole ratio, still a candidate
    assert dbx.split_candidates(odd)[0]["whole"] is False


def test_receipt_never_precedes_the_exchange_close() -> None:
    c = dbx.closes_from_statistics(stats([("NVDA", D, 11, 100.0, "21:00:00.000005", "21:00:00.000002")]))
    f, _ = dbx.daily_bars_frame(c)
    assert f.loc[0, "received_at"] == T("21:00:00.000005")  # receive clock trailed the exchange by 3 µs


def test_daily_bars_apply_configured_splits_and_refuse_unconfirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    c = dict(dbx.cfg())
    c["splits"] = [{"symbol": "NVDA", "ex_date": date(2024, 6, 5), "ratio": 10, "status": "proposed"}]
    monkeypatch.setattr(dbx, "cfg", lambda: c)
    good = _closes("NVDA", [1200.0, 1210.0, 121.5, 122.0])
    bad = _closes("ABC", [100.0, 29.0])
    f, refused = dbx.daily_bars_frame(pd.concat([good, bad], ignore_index=True))
    assert set(refused) == {"ABC"} and set(f["security_id"]) == {"sec_nvda"}
    ix = with_index(f).set_index("session_date")
    assert ix.loc[date(2024, 6, 5), "day_ret"] == pytest.approx(121.5 * 10 / 1210 - 1)  # not a -90% drop
    assert (f["dividend_cash"] == 0).all()
    assert (f["available_at"] > f["received_at"]).all() and (f["received_at"] >= f["official_close_ts"]).all()


# --------------------------------------------------------------------------- provider reads and the as_of guard
def _cache(tmp_path: Path) -> Path:
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache/quotes_1s").mkdir()
    dbx._write(dbx.layer_from_bbo(bbo([("NVDA", "14:29:59", "14:29:58", 100.0, 100.02)])), tmp_path / "cache/quotes_1s/2026-12-01.parquet")  # fmt: skip
    dbx._write(dbx.closes_from_statistics(stats([("NVDA", D, 11, 100.5, "21:00:00.4", "21:00:01")])), tmp_path / "cache/closes.parquet")  # fmt: skip
    return tmp_path


def test_provider_reads_and_refuses_lookahead(tmp_path: Path) -> None:
    root = _cache(tmp_path)
    p = dbx.DatabentoProvider(root)
    oc = p.get_official_close("NVDA", D)
    assert oc is not None and oc.price == 100.5 and oc.source == "databento_listing_exchange_close"
    assert p.get_official_close("NVDA", date(2026, 12, 2)) is None
    assert len(p.quotes_1s(["NVDA"], T("14:30:00"), T("14:31:00"))) == 61
    early = dbx.DatabentoProvider(root, as_of=T("21:00:00.9").to_pydatetime())  # close sent, not yet received
    with pytest.raises(LookaheadError):
        early.get_official_close("NVDA", D)
    with pytest.raises(LookaheadError):
        early.quotes_1s(["NVDA"], T("20:59:00"), T("21:00:00.95"))
    assert len(early.quotes_1s(["NVDA"], T("20:59:00"), T("20:59:59"))) == 60


def test_provider_factory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MARKETDATA_PROVIDER", "nope")
    with pytest.raises(ValueError):
        dbx.provider()
    monkeypatch.setenv("MARKETDATA_PROVIDER", "databento")
    monkeypatch.setattr(dbx, "cache_dir", lambda: _cache(tmp_path))
    assert isinstance(dbx.provider(), dbx.DatabentoProvider)


# --------------------------------------------------------------------------- live feed: off by default
class FakeLive:
    def __init__(self, records: list[Any]) -> None:
        self.records, self.subs = records, []
        self.symbology_map = {7: "NVDA"}

    def subscribe(self, **k: Any) -> None:
        self.subs.append(k["schema"])

    def __aiter__(self) -> Any:
        async def gen() -> Any:
            for r in self.records:
                yield r

        return gen()


def _q(bid: int, ask: int, ts: int) -> Any:
    return SimpleNamespace(instrument_id=7, ts_event=ts, price=dbx.UNDEF_PRICE,
                           levels=[SimpleNamespace(bid_px=bid, ask_px=ask)])  # fmt: skip


async def _collect(p: dbx.DatabentoProvider) -> list[Any]:
    return [t async for t in p.stream_quotes(["NVDA"])]


def test_live_is_off_by_default_and_never_starts_on_its_own(tmp_path: Path) -> None:
    fake = FakeLive([])
    p = dbx.DatabentoProvider(_cache(tmp_path), live_factory=lambda k: fake)
    with pytest.raises(RuntimeError, match="live is off"):
        asyncio.run(_collect(p))
    assert fake.subs == []


def test_live_records_become_ticks_with_halts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    c = dict(dbx.cfg())
    c["live"] = {"enabled": True}
    monkeypatch.setattr(dbx, "cfg", lambda: c)
    monkeypatch.setattr(dbx, "api_key", lambda: "db-test")
    ts = int(T("15:00:00").value)
    recs = [_q(100_000_000_000, 100_020_000_000, ts),
            SimpleNamespace(instrument_id=7, is_trading="N", reason=0),
            _q(101_000_000_000, 101_010_000_000, ts + 10**9),
            SimpleNamespace(instrument_id=99, ts_event=ts, levels=[])]  # fmt: skip
    fake = FakeLive(recs)
    ticks = asyncio.run(_collect(dbx.DatabentoProvider(_cache(tmp_path), live_factory=lambda k: fake)))
    assert fake.subs == ["cbbo-1s", "status"]
    assert [(t.bid, t.halted) for t in ticks] == [(100.0, False), (101.0, True)]
    assert ticks[0].last is None and ticks[0].quote_ts == T("15:00:00").to_pydatetime()


# --------------------------------------------------------------------------- daily bars into the database
def test_databento_daily_bars_load_append_only(conn) -> None:  # type: ignore[no-untyped-def]
    f, _ = dbx.daily_bars_frame(_closes("NVDA", [120.0, 121.0, 122.0], start=date(2026, 11, 2)))
    assert all(v is None for v in f["volume"])  # NULL, never NaN ("nan" breaks COPY)
    assert ingest_bars(conn, f, dbx.SOURCE_ID)["inserted"] == 3
    assert ingest_bars(conn, f, dbx.SOURCE_ID)["unchanged"] == 3
    late = load_bars(
        conn, ["sec_nvda"], date(2026, 11, 2), date(2026, 11, 4), datetime(2026, 11, 4, 20, 10, tzinfo=UTC)
    )
    assert list(late["session_date"]) == [date(2026, 11, 2), date(2026, 11, 3)]  # 11-04 not yet available
    src = conn.execute("select license_scope from data_sources where source_id = 'src_databento'").fetchone()
    assert src is not None


def test_cli_provider_choice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fixture_path: Path) -> None:
    from sr import cli
    from sr.marketdata.providers.fixture import FixtureProvider

    assert isinstance(cli._provider(str(fixture_path)), FixtureProvider)  # --fixture wins
    monkeypatch.setenv("MARKETDATA_PROVIDER", "databento")
    monkeypatch.setattr(dbx, "cache_dir", lambda: _cache(tmp_path))
    p = cli._provider(None, T("21:00:00.9").to_pydatetime())
    assert isinstance(p, dbx.DatabentoProvider) and p.as_of == T("21:00:00.9")
    monkeypatch.setenv("MARKETDATA_PROVIDER", "fixture")
    with pytest.raises(ValueError):
        cli._provider(None)


# --------------------------------------------------------------------------- 1-minute history layer (OQ-84)
def test_minute_layer_is_the_book_at_each_minute_end() -> None:
    raw = bbo([
        ("NVDA", "14:31:00", "14:30:20", 100.0, 100.02),  # ts_event is the last TRADE, not the book time
        ("NVDA", "14:32:00.300", "14:31:59", 101.0, 101.02),  # received after 14:32:00 → first used at 14:33
    ])  # fmt: skip
    f = dbx.layer_from_bbo(raw, freq="1min").set_index("ts")
    assert f.index.min() == T("14:31:00") and f.index.max() == T("21:00:00") and len(f) == 390
    assert f.loc[T("14:31:00"), "quote_ts"] == T("14:31:00") == f.loc[T("14:31:00"), "received_at"]
    assert f.loc[T("14:32:00"), "bid"] == 100.0 and f.loc[T("14:33:00"), "bid"] == 101.0
    assert f.loc[T("14:32:00"), "quote_ts"] == T("14:31:00")  # no record of its own → shows as a minute old


def test_split_adjust_divides_sessions_before_the_ex_date() -> None:
    layer = dbx.layer_from_bbo(bbo([("NVDA", "14:31:00", "14:31:00", 1200.0, 1200.2),
                                    ("AMD", "14:31:00", "14:31:00", 100.0, 100.02)]), freq="1min")  # fmt: skip
    fac = dbx.split_factors([{"symbol": "NVDA", "ex_date": "2026-12-02", "ratio": 10},
                             {"symbol": "NVDA", "ex_date": "2027-01-04", "ratio": 2}])  # fmt: skip
    before = dbx.split_adjust(layer, D, fac)
    nv = before[before["symbol"] == "NVDA"]
    assert nv["bid"].iloc[0] == pytest.approx(60.0) and nv["ask"].iloc[0] == pytest.approx(60.01)
    assert (before[before["symbol"] == "AMD"]["bid"] == 100.0).all()
    after = dbx.split_adjust(layer, date(2027, 1, 4), fac)
    assert (after[after["symbol"] == "NVDA"]["bid"] == 1200.0).all()


def test_minute_provider_reads_its_own_layer_and_refuses_lookahead(tmp_path: Path) -> None:
    (tmp_path / "cache/quotes_1m").mkdir(parents=True)
    dbx._write(dbx.layer_from_bbo(bbo([("NVDA", "14:31:00", "14:31:00", 100.0, 100.02)]), freq="1min"),
               tmp_path / "cache/quotes_1m/2026-12-01.parquet")  # fmt: skip
    p = dbx.DatabentoProvider(tmp_path, layer="quotes_1m")
    assert p.resolution == "1m" and p.sessions == [D]
    assert len(p.quotes_1s(["NVDA"], T("14:30:00"), T("14:40:00"))) == 10
    early = dbx.DatabentoProvider(tmp_path, as_of=T("14:35:00").to_pydatetime(), layer="quotes_1m")
    with pytest.raises(LookaheadError):
        early.quotes_1s(["NVDA"], T("14:30:00"), T("14:40:00"))
    with pytest.raises(ValueError):
        dbx.DatabentoProvider(tmp_path, layer="quotes_5m")
