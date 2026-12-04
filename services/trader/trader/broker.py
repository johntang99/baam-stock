"""Broker adapters (roadmap-0.3 §3.4 BrokerAdapter; CLAUDE.md: paper first, real broker off; DP 7.02; AC-78, AC-85).

- BrokerAdapter: what the trader needs from any broker (submit / cancel market-on-close orders, fills, positions,
  equity, connection state).
- PaperBroker: a simulated broker. Market-on-close orders fill at the session's official close (from a price
  function, normally the research system's daily bars) once that close is known; positions and cash are tracked;
  tests can disconnect it, make it reject orders or make its book disagree with ours.
- RealBroker: deliberately NOT implemented. Constructing it raises: no real broker has been chosen, the repository
  holds no broker credentials, and real orders are off (CLAUDE.md, trade execution). A real adapter is written only after a
  broker is chosen, and even then is used only when a signed mode change, the TRADER_REAL_ORDERS flag set by a person
  and a `real` account all say so.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from trader.core import is_session, new_id, previous_session, session_close


@dataclass(frozen=True)
class BrokerOrder:
    client_order_id: str
    security_id: str
    side: str  # buy | sell
    qty: float
    session_date: date  # market-on-close of this session


@dataclass(frozen=True)
class BrokerFill:
    broker_fill_id: str
    broker_order_id: str
    client_order_id: str
    qty: float
    price: float
    fee: float
    filled_at: datetime


class BrokerRejected(RuntimeError):
    pass


class BrokerDisconnected(RuntimeError):
    pass


class RealOrdersDisabled(RuntimeError):
    pass


class BrokerAdapter(Protocol):
    kind: str  # paper | real

    def connected(self) -> bool: ...
    def submit(self, o: BrokerOrder) -> str: ...
    def cancel(self, broker_order_id: str) -> bool: ...
    def fills(self, now: datetime) -> list[BrokerFill]: ...
    def positions(self) -> dict[str, float]: ...
    def equity(self, now: datetime) -> float: ...


def last_closed_session(now: datetime) -> date:
    d = now.date()
    if is_session(d) and now >= session_close(d):
        return d
    return previous_session(d)


@dataclass
class PaperBroker:
    """SYNTHETIC simulated broker. `price(security_id, session_date)` returns the official close or None."""

    price: Callable[[str, date], float | None]
    cash: float = 1_000_000.0
    fee_bp: float = 0.5
    kind: str = "paper"
    is_connected: bool = True
    reject_next: int = 0
    open: dict[str, BrokerOrder] = field(default_factory=dict)
    held: dict[str, float] = field(default_factory=dict)
    done: list[BrokerFill] = field(default_factory=list)
    _reported: int = 0

    def connected(self) -> bool:
        return self.is_connected

    def _check(self) -> None:
        if not self.is_connected:
            raise BrokerDisconnected("paper broker disconnected (simulated)")

    def submit(self, o: BrokerOrder) -> str:
        self._check()
        if self.reject_next > 0:
            self.reject_next -= 1
            raise BrokerRejected("rejected by the paper broker (simulated)")
        bid = new_id("pbo")
        self.open[bid] = o
        return bid

    def cancel(self, broker_order_id: str) -> bool:
        self._check()
        return self.open.pop(broker_order_id, None) is not None

    def fills(self, now: datetime) -> list[BrokerFill]:
        """Fills every open order whose session close has passed and whose official close is known; returns the
        fills not reported before."""
        self._check()
        for bid, o in list(self.open.items()):
            if now < session_close(o.session_date):
                continue
            px = self.price(o.security_id, o.session_date)
            if px is None:
                continue
            sign = 1 if o.side == "buy" else -1
            fee = abs(o.qty * px) * self.fee_bp / 1e4
            self.cash -= sign * o.qty * px + fee
            self.held[o.security_id] = self.held.get(o.security_id, 0.0) + sign * o.qty
            self.done.append(
                BrokerFill(
                    new_id("pbf"), bid, o.client_order_id, o.qty, px, fee, session_close(o.session_date)
                )
            )
            del self.open[bid]
        out = self.done[self._reported :]
        self._reported = len(self.done)
        return out

    def positions(self) -> dict[str, float]:
        self._check()
        return {k: v for k, v in self.held.items() if abs(v) > 1e-9}

    def equity(self, now: datetime) -> float:
        """Cash plus positions marked at the latest official close known by `now`."""
        self._check()
        d = last_closed_session(now)
        total = float(self.cash)
        for s, q in self.held.items():
            px: float | None = None
            x = d
            for _ in range(10):
                px = self.price(s, x)
                if px is not None:
                    break
                x = previous_session(x)
            total += q * (px or 0.0)
        return total


BROKER_ENV = "TRADER_BROKER"  # overrides config `broker`: paper | alpaca_paper (no real broker is selectable)
BROKERS = ("paper", "alpaca_paper")


def broker_name() -> str:
    from trader.core import config

    name = os.environ.get(BROKER_ENV) or str(config().get("broker", "paper"))
    if name not in BROKERS:
        raise RealOrdersDisabled(f"unknown broker {name!r}: only {', '.join(BROKERS)} exist (no real broker)")
    return name


def make_broker(price: Callable[[str, date], float | None]) -> BrokerAdapter:
    """The configured broker. Both choices are simulated money: the in-process PaperBroker or Alpaca's paper endpoint."""
    if broker_name() == "alpaca_paper":
        from trader.alpaca import AlpacaPaperBroker

        return AlpacaPaperBroker()
    return PaperBroker(price=price)


class RealBroker:
    """Not implemented on purpose (see the module docstring)."""

    kind = "real"

    def __init__(self, *_: object, **__: object) -> None:
        raise RealOrdersDisabled(
            "no real broker adapter exists in this repository; real orders are off (CLAUDE.md, trade execution). "
            "A real adapter is added only after a broker is chosen, and used only with a signed mode change, "
            "the TRADER_REAL_ORDERS flag set by a person and a `real` account."
        )
