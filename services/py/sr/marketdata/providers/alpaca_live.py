"""Alpaca free real-time IEX stream (OQ-95): quotes, trades and trading status over the market-data websocket.

Alert-only. The free plan streams IEX's own book, not the NBBO: one venue, about 2-3% of volume, with spreads
far wider than the consolidated quote. It feeds the intraday move watcher (`sr/marketdata/move_watch.py`) and
nothing else. No forecast, snapshot or settlement reads it (D-05 needs the NBBO mid).

OFF unless `config/marketdata.yaml alpaca.live.enabled` is true or the environment variable it names is "1" (set
on the server by a person). Keys: ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY (paper-account keys carry the
free data plan). The free plan allows one stream connection and 30 symbols.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from sr.config import load
from sr.marketdata.providers.base import QuoteTick

log = logging.getLogger("sr.marketdata.alpaca_live")
SOURCE_ID = "src_alpaca_iex"
# Trading-status codes (CTA numeric, UTP letters). Halt: CTA 2, UTP H; LULD pause: UTP P or a LUD* reason.
HALT_CODES = {"2", "H"}
PAUSE_CODES = {"P"}
RESUME_CODES = {"3", "T", "Q"}


def cfg() -> dict[str, Any]:
    return dict(load("marketdata")["alpaca"]["live"])


def enabled() -> bool:
    c = cfg()
    return bool(c["enabled"]) or os.environ.get(str(c["enabled_env"]), "") == "1"


def sid_of(symbol: str) -> str:
    return f"sec_{symbol.lower()}"


def _ts(v: str) -> datetime:
    return pd.Timestamp(v).tz_convert("UTC").to_pydatetime(warn=False)


class TickState:
    """Per-symbol last trade price and halt state, carried between messages."""

    def __init__(self) -> None:
        self.last: dict[str, float] = {}
        self.halt: dict[str, tuple[bool, bool]] = {}


def message_to_ticks(
    msgs: list[dict[str, Any]],
    state: TickState,
    received_at: datetime,
    sid: Callable[[str], str] = sid_of,
) -> list[QuoteTick]:
    """Decoded websocket messages -> QuoteTicks. Only quotes become ticks; trades update `last`, status messages
    update the halt state. A one-sided IEX book (bid or ask 0) is dropped. Errors raise."""
    out: list[QuoteTick] = []
    for m in msgs:
        kind, sym = m.get("T"), m.get("S")
        if kind == "error":
            raise RuntimeError(f"alpaca stream error {m.get('code')}: {m.get('msg')}")
        if kind == "t" and sym:
            state.last[sym] = float(m["p"])
        elif kind == "s" and sym:
            code, reason = str(m.get("sc", "")), str(m.get("rc", ""))
            if code in HALT_CODES or code in PAUSE_CODES:
                luld = code in PAUSE_CODES or reason.startswith("LUD")
                state.halt[sym] = (not luld, luld)
            elif code in RESUME_CODES:
                state.halt[sym] = (False, False)
        elif kind == "q" and sym:
            bid, ask = float(m.get("bp") or 0.0), float(m.get("ap") or 0.0)
            if bid <= 0 or ask <= 0:
                continue
            halted, luld = state.halt.get(sym, (False, False))
            out.append(
                QuoteTick(
                    sym, sid(sym), _ts(m["t"]), received_at, bid, ask, state.last.get(sym), halted, luld
                )
            )
    return out


def subscription(symbols: list[str], status_symbols: list[str] | None, limit: int) -> dict[str, list[str]]:
    """The free plan counts every (channel, symbol) pair against `limit`. Quotes for every symbol come first; halt
    status for `status_symbols` (default: all) fills what is left. Trades are not subscribed (the rules read
    the mid). Too many quote symbols raise."""
    if len(symbols) > limit:
        raise ValueError(f"{len(symbols)} quote symbols > the free plan's {limit}")
    room = limit - len(symbols)
    return {
        "quotes": list(symbols),
        "statuses": list(status_symbols if status_symbols is not None else symbols)[:room],
    }


class AlpacaIexStream:
    """`stream_quotes(symbols)`: an async iterator of QuoteTicks. One connection; the caller reconnects."""

    source_id = SOURCE_ID

    def __init__(
        self, key_id: str | None = None, secret: str | None = None, status_symbols: list[str] | None = None
    ) -> None:
        self.key_id = key_id or os.environ.get("ALPACA_PAPER_KEY_ID", "")
        self.secret = secret or os.environ.get("ALPACA_PAPER_SECRET_KEY", "")
        self.status_symbols = status_symbols

    async def stream_quotes(self, symbols: list[str]) -> AsyncIterator[QuoteTick]:
        if not enabled():
            raise RuntimeError(
                "Alpaca live stream is off (config/marketdata.yaml alpaca.live.enabled or its env switch)"
            )
        if not (self.key_id and self.secret):
            raise RuntimeError("ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY are not set")
        c = cfg()
        sub = subscription(symbols, self.status_symbols, int(c["max_symbols"]))
        import aiohttp

        state = TickState()
        async with aiohttp.ClientSession() as s, s.ws_connect(str(c["url"]), heartbeat=30) as ws:
            await ws.send_str(json.dumps({"action": "auth", "key": self.key_id, "secret": self.secret}))
            await ws.send_str(json.dumps({"action": "subscribe", **sub}))
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        raise ConnectionError(f"alpaca stream closed: {msg.type}")
                    continue
                for tick in message_to_ticks(json.loads(msg.data), state, datetime.now(UTC)):
                    yield tick
