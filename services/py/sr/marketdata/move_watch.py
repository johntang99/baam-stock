"""Intraday move watcher on the free Alpaca IEX stream (OQ-95). Alert only: no database, forecast or order.

Ticks go through the same md-ingest 1-second layer as the fixture (`LiveIngest` -> `LiveQuoteStore`). Every
`scan_every_s` in regular hours the existing `MoveScanner` (config/market_move_rules.yaml) runs for each target
against its peer basket (`peer_basket_of`, equal weight without itself). Quotes are qualified with the alert-only
profile `alpaca.live.quote_rules` (IEX spreads are too wide for qr-0.1; D-05 is untouched because nothing here is
a forecast input). A hit is appended to `<out_dir>/moves/<session_date>.jsonl` and sent through the ops notifier
(config/ops.yaml; the server mails), capped per day.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.features.event_feats import peer_basket_of
from sr.ids import new_id
from sr.marketdata.live import LiveIngest, LiveQuoteStore
from sr.marketdata.providers.alpaca_live import SOURCE_ID, cfg, sid_of
from sr.marketdata.providers.base import QuoteTick
from sr.marketdata.quote_rules import QuoteRules, evaluate_quotes
from sr.ops.notify import Alert, Notifier
from sr.snapshot.triggers import MoveScanner
from sr.timeguard import ensure_utc

log = logging.getLogger("sr.marketdata.move_watch")
ET = "America/New_York"


def alert_quote_rules() -> QuoteRules:
    base = dict(load("quote_rules"))
    over = cfg()["quote_rules"]
    base["qualifying"] = {**base["qualifying"], **over["qualifying"]}
    base["quote_rule_version"] = over["version"]
    return QuoteRules.from_config(base)


def peers(ticker: str) -> list[str]:
    cons = load("benchmarks")[peer_basket_of(sid_of(ticker))]["constituents"]
    return [str(c).upper() for c in cons if str(c).upper() != ticker.upper()]


def watch_symbols(targets: list[str]) -> list[str]:
    return sorted({t.upper() for t in targets} | {p for t in targets for p in peers(t)})


@dataclass
class MoveWatch:
    targets: list[str]
    clock: Callable[[], datetime]
    notifier: Notifier | None = None
    out_dir: Path | None = None
    hits: list[dict[str, Any]] = field(default_factory=list)
    notified: int = 0
    headlines: Callable[[str, datetime], list[dict[str, Any]]] | None = (
        None  # OQ-96: recent news for the mail
    )

    def __post_init__(self) -> None:
        self.targets = [t.upper() for t in self.targets]
        self.symbols = watch_symbols(self.targets)
        self.store = LiveQuoteStore(self.clock, SOURCE_ID, synthetic=False)
        self.ingest = LiveIngest(self.store, {s: sid_of(s) for s in self.symbols})
        self.scanner = MoveScanner()
        self.rules = alert_quote_rules()
        self.weights = {t: {sid_of(p): 1.0 / len(peers(t)) for p in peers(t)} for t in self.targets}
        self.read_back = timedelta(
            minutes=max(int(r.get("regular_window_min", 0)) for r in load("market_move_rules")["rules"])
            + int(self.rules.median_window_min)
        )

    def on_tick(self, tick: QuoteTick) -> None:
        self.ingest.on_tick(tick)

    def step(self, now: datetime) -> list[dict[str, Any]]:
        """Emit the 1-second rows up to now; in regular hours, scan every target. Returns the new hits."""
        t = ensure_utc(now, "now").to_pydatetime()
        self.ingest.advance_to(t)
        s = get_calendar().session_for_instant(t)
        if not (s.open_at and s.close_at and s.open_at <= t < s.close_at):
            return []
        ids = [sid_of(x) for x in self.symbols]
        have = self.store.security_ids
        raw = self.store.quotes_1s([i for i in ids if i in have], t - self.read_back, t)
        if raw.empty:
            return []
        q = evaluate_quotes(raw, self.rules)
        q.loc[~q["is_qualifying"].astype(bool), "mid"] = float("nan")  # a thin IEX book's mid never counts
        new = []
        for tk in self.targets:
            for c in self.scanner.scan(q, sid_of(tk), t, weights=self.weights[tk]):
                new.append(self._record(tk, c.rule_id or "", float(c.move_pct or 0.0), t, q, s.session_date))
        return new

    def _record(
        self, ticker: str, rule_id: str, move: float, t: datetime, q: pd.DataFrame, day: Any
    ) -> dict[str, Any]:
        mine = q[(q["security_id"] == sid_of(ticker)) & q["mid"].notna()]
        mid = float(mine.iloc[-1]["mid"]) if not mine.empty else None
        kind = "vs peers" if rule_id.startswith("move_rel") else "in 15 min"
        unit = "pp" if rule_id.startswith("move_rel") else "%"
        at_et = pd.Timestamp(t).tz_convert(ET).strftime("%H:%M ET")
        hit = {
            "symbol": ticker,
            "rule_id": rule_id,
            "move": round(move, 3),
            "at": pd.Timestamp(t).isoformat(),
            "iex_mid": None if mid is None else round(mid, 4),
            "source_id": SOURCE_ID,
            "quote_rule_version": self.rules.version,
            "synthetic": False,
        }
        msg = (
            f"{ticker} {move:+.2f}{unit} {kind} at {at_et} (IEX mid {mid}); rule {rule_id}. "
            "IEX-only quotes from the free feed: an alert to look, not a signal."
        )
        if self.headlines is not None:
            try:
                hs = self.headlines(ticker, t)
            except Exception as e:  # noqa: BLE001 (news is a courtesy: never block the alert)
                log.warning("headlines for %s failed: %s", ticker, e)
                hs = None
            if hs is not None:
                hit["headlines"] = hs
                lines = [
                    f"- {pd.Timestamp(h['created_at']).tz_convert(ET).strftime('%m-%d %H:%M ET')} {h['headline']}"
                    for h in hs
                ]
                msg += "\nRecent headlines (Alpaca free news):\n" + (
                    "\n".join(lines) or "- none in the last 3 h"
                )
        self.hits.append(hit)
        if self.out_dir is not None:
            d = self.out_dir / "moves"
            d.mkdir(parents=True, exist_ok=True)
            with (d / f"{day.isoformat()}.jsonl").open("a") as f:
                f.write(json.dumps(hit) + "\n")
        log.warning(msg)
        if self.notifier is not None and self.notified < int(cfg()["max_notifications_per_day"]):
            self.notifier.send(Alert(new_id("alert"), "warning", "market_move", ticker, msg))
            self.notified += 1
        return hit


async def run_session(
    watch: MoveWatch,
    stream: Any,
    until: datetime,
    now: Callable[[], datetime],
    every_s: float,
    backoff_s: float = 5.0,
) -> None:
    """Consume the stream in the background (reconnecting with backoff) and scan every `every_s` until `until`."""

    async def consume() -> None:
        wait = backoff_s
        while True:
            try:
                async for tick in stream.stream_quotes(watch.symbols):
                    watch.on_tick(tick)
                    wait = backoff_s
            except asyncio.CancelledError:
                raise
            except (RuntimeError, ValueError):
                raise  # switched off, keys missing, too many symbols, auth failure: do not retry
            except Exception as e:  # noqa: BLE001 (network drops: reconnect)
                log.warning("alpaca stream dropped (%s); reconnecting in %.0f s", e, wait)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 300.0)

    task = asyncio.create_task(consume())
    last_log = now()
    try:
        while now() < until:
            await asyncio.sleep(every_s)
            if task.done():
                task.result()  # re-raise a fatal stream error
            t = now()
            watch.step(t)
            if t - last_log >= timedelta(minutes=30):
                m = watch.ingest.metrics(t)
                log.info("move watch: %d hits, stale %s", len(watch.hits), m["stale_symbols"])
                last_log = t
    finally:
        task.cancel()
