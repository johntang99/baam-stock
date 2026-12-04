"""OQ-95: Alpaca free IEX stream -> intraday move alerts. Synthetic / 虚构 ticks only; no network."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from sr.marketdata.move_watch import MoveWatch, watch_symbols
from sr.marketdata.providers.alpaca_live import (
    AlpacaIexStream,
    TickState,
    enabled,
    message_to_ticks,
    subscription,
)
from sr.marketdata.providers.base import QuoteTick
from sr.ops.notify import LogNotifier
from sr.timeguard import LookaheadError

RECV = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def test_messages_to_ticks() -> None:
    st = TickState()
    msgs = [
        {"T": "t", "S": "NVDA", "p": 138.21, "t": "2026-12-01T15:00:00Z"},
        {"T": "q", "S": "NVDA", "bp": 138.0, "ap": 138.4, "t": "2026-12-01T15:00:00.5Z"},
        {"T": "q", "S": "MU", "bp": 0, "ap": 700.0, "t": "2026-12-01T15:00:00.5Z"},  # one-sided: dropped
        {"T": "s", "S": "AMD", "sc": "P", "rc": "LUDP", "t": "2026-12-01T15:00:00Z"},
        {"T": "q", "S": "AMD", "bp": 100.0, "ap": 100.2, "t": "2026-12-01T15:00:01Z"},
    ]
    ticks = message_to_ticks(msgs, st, RECV)
    assert [k.symbol for k in ticks] == ["NVDA", "AMD"]
    assert ticks[0].last == 138.21 and ticks[0].security_id == "sec_nvda"
    assert ticks[0].quote_ts == datetime(2026, 12, 1, 15, 0, 0, 500000, tzinfo=UTC)
    assert (ticks[1].halted, ticks[1].luld_pause) == (False, True)
    st2 = message_to_ticks([{"T": "s", "S": "AMD", "sc": "T"}], st, RECV)
    assert st2 == [] and st.halt["AMD"] == (False, False)
    message_to_ticks([{"T": "s", "S": "AMD", "sc": "H", "rc": "T1"}], st, RECV)
    assert st.halt["AMD"] == (True, False)
    with pytest.raises(RuntimeError, match="405"):
        message_to_ticks([{"T": "error", "code": 405, "msg": "symbol limit exceeded"}], st, RECV)


def test_subscription_fits_the_free_plan() -> None:
    syms = watch_symbols(["NVDA", "AMD", "AVGO", "MU", "TSM", "MRVL", "AAPL", "AMZN", "TSLA", "SPCX"])
    sub = subscription(syms, ["NVDA", "AMD", "AVGO", "MU", "TSM", "MRVL", "AAPL", "AMZN", "TSLA", "SPCX"], 30)
    assert len(sub["quotes"]) + len(sub["statuses"]) <= 30
    assert "trades" not in sub and len(sub["quotes"]) == len(syms)
    with pytest.raises(ValueError):
        subscription([f"S{i}" for i in range(31)], None, 30)


def test_stream_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SR_ALPACA_LIVE", raising=False)
    assert not enabled()

    async def first() -> None:
        async for _ in AlpacaIexStream("k", "s").stream_quotes(["NVDA"]):
            break

    with pytest.raises(RuntimeError, match="off"):
        asyncio.run(first())
    monkeypatch.setenv("SR_ALPACA_LIVE", "1")
    assert enabled()


OPEN = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)  # Tuesday 09:30 ET


def _feed(watch: MoveWatch, until: datetime, nvda: dict[datetime, float], wide_after: datetime | None = None):
    """Quotes every 10 s from the open; NVDA follows `nvda` (piecewise from each key), peers flat at 100."""
    t = OPEN
    keys = sorted(nvda)
    while t <= until:
        for s in watch.symbols:
            mid = 100.0
            spread = 0.02
            if s == "NVDA":
                mid = next(nvda[k] for k in reversed(keys) if k <= t)
            if s == "AMD" and wide_after is not None and t >= wide_after:
                mid, spread = 130.0, 10.0  # a thin book: 30% higher mid but ~7.7% wide
            watch.on_tick(QuoteTick(s, f"sec_{s.lower()}", t, t + timedelta(milliseconds=20),
                                    mid - spread / 2, mid + spread / 2, None))  # fmt: skip
        t += timedelta(seconds=10)


def test_move_watch_alerts_on_a_drop_and_ignores_thin_books(tmp_path) -> None:
    now = {"t": OPEN}
    n = LogNotifier()
    w = MoveWatch(["NVDA", "AMD"], lambda: now["t"], notifier=n, out_dir=tmp_path)
    end = OPEN + timedelta(minutes=30)
    _feed(w, end, {OPEN: 100.0, OPEN + timedelta(minutes=20): 96.0}, wide_after=OPEN + timedelta(minutes=20))
    hits = []
    t = OPEN + timedelta(minutes=1)
    while t <= end:
        now["t"] = t
        hits += w.step(t)
        t += timedelta(seconds=15)
    rules = {(h["symbol"], h["rule_id"]) for h in hits}
    assert ("NVDA", "move_abs_v1") in rules and ("NVDA", "move_rel_basket_v1") in rules
    assert not any(h["symbol"] == "AMD" for h in hits)  # the wide AMD book never counts
    nv = next(h for h in hits if h["rule_id"] == "move_abs_v1")
    assert nv["move"] == pytest.approx(-4.0, abs=0.01) and nv["synthetic"] is False
    assert len([h for h in hits if h["rule_id"] == "move_abs_v1"]) == 1  # cooldown: one alert per 15 min
    assert {a.kind for a in n.sent} == {"market_move"} and "NVDA" in n.sent[0].message
    lines = (tmp_path / "moves" / "2026-12-01.jsonl").read_text().splitlines()
    assert [json.loads(x)["rule_id"] for x in lines] == [h["rule_id"] for h in hits]


def test_move_watch_never_sees_ticks_received_after_now() -> None:
    """Negative as_of test: a drop received after `now` must not fire, and reading past the clock raises."""
    now = {"t": OPEN}
    w = MoveWatch(["NVDA"], lambda: now["t"])
    t_drop = OPEN + timedelta(minutes=20)
    _feed(w, OPEN + timedelta(minutes=30), {OPEN: 100.0, t_drop: 90.0})
    t = OPEN + timedelta(minutes=1)
    hits = []
    while t < t_drop:  # the 90.0 quotes exist in the inbox but were received after every step time
        now["t"] = t
        hits += w.step(t)
        t += timedelta(seconds=15)
    assert hits == []
    with pytest.raises(LookaheadError):
        w.store.quotes_1s(["sec_nvda"], OPEN, now["t"] + timedelta(seconds=1))
