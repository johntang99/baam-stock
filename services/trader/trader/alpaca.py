"""Alpaca PAPER broker adapter (roadmap-0.3 §3.4 BrokerAdapter; CLAUDE.md 交易执行; OQ-81).

Talks only to Alpaca's paper-trading endpoint (simulated money). The URL is fixed below and cannot be changed by
configuration or environment, so this class can never send a real order. A real-money Alpaca adapter does not exist
here (`broker.RealBroker` still refuses to construct).

Credentials come from the environment only: ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY (`.env.local` on a
developer machine, the trader host's env file in production; never in the repository).

Orders are market-on-close (`time_in_force: cls`) for TODAY's session, with whole shares only (Alpaca does not take
fractional quantities on closing orders; `config/trader.yaml whole_shares: true` makes the engine size in whole
shares). Fees: Alpaca charges no commission; regulatory fees are separate account activities and are not attributed
to fills (fee = 0).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from trader.broker import BrokerDisconnected, BrokerFill, BrokerOrder, BrokerRejected

PAPER_URL = "https://paper-api.alpaca.markets"  # fixed on purpose: never a live URL
KEY_ENV = "ALPACA_PAPER_KEY_ID"
SECRET_ENV = "ALPACA_PAPER_SECRET_KEY"
ET = ZoneInfo("America/New_York")

# (method, path, body or None) -> (status, parsed json or None)
Http = Callable[[str, str, dict[str, Any] | None], tuple[int, Any]]


def symbol_of(security_id: str) -> str:
    return security_id.removeprefix("sec_").upper()


def security_of(symbol: str) -> str:
    return "sec_" + symbol.lower()


def _ts(v: str) -> datetime:
    return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(UTC)


def urllib_http(key_id: str, secret: str, timeout: float = 10.0) -> Http:
    def call(method: str, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        req = urllib.request.Request(
            PAPER_URL + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret,
                     "Content-Type": "application/json", "User-Agent": "baam-stock-trader/1.0"},
            method=method,
        )  # fmt: skip
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https URL)
                raw = r.read()
                return int(r.status), (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return int(e.code), json.loads(raw) if raw else None
            except ValueError:
                return int(e.code), {"message": raw[:200].decode(errors="replace")}
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise BrokerDisconnected(f"alpaca paper unreachable: {type(e).__name__}") from e

    return call


class AlpacaPaperBroker:
    """BrokerAdapter for an Alpaca paper account. `http` is injectable for tests."""

    kind = "paper"

    def __init__(self, http: Http | None = None, today: Callable[[], date] | None = None) -> None:
        if http is None:
            key, secret = os.environ.get(KEY_ENV, ""), os.environ.get(SECRET_ENV, "")
            if not key or not secret:
                raise BrokerDisconnected(f"{KEY_ENV} / {SECRET_ENV} are not set")
            http = urllib_http(key, secret)
        self.http = http
        self.today = today or (lambda: datetime.now(ET).date())
        self._client_ids: dict[str, str] = {}  # broker order id -> our client_order_id

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        status, data = self.http(method, path, body)
        if status in (401, 403) and method == "GET":
            raise BrokerDisconnected(f"alpaca paper refused the credentials ({status})")
        if status >= 500 or status == 429:
            raise BrokerDisconnected(f"alpaca paper error {status}")
        return status, data

    def connected(self) -> bool:
        try:
            return self._call("GET", "/v2/clock")[0] == 200
        except BrokerDisconnected:
            return False

    def submit(self, o: BrokerOrder) -> str:
        if o.session_date != self.today():
            raise BrokerRejected(f"market-on-close for {o.session_date} can only be sent on that session")
        if o.qty <= 0 or abs(o.qty - round(o.qty)) > 1e-9:
            raise BrokerRejected(f"alpaca closing orders take whole shares only (qty {o.qty})")
        body = {"symbol": symbol_of(o.security_id), "qty": str(int(round(o.qty))), "side": o.side,
                "type": "market", "time_in_force": "cls", "client_order_id": o.client_order_id}  # fmt: skip
        status, data = self._call("POST", "/v2/orders", body)
        if status != 200:
            msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
            raise BrokerRejected(f"alpaca paper rejected the order ({status}): {msg}"[:300])
        self._client_ids[data["id"]] = o.client_order_id
        return str(data["id"])

    def cancel(self, broker_order_id: str) -> bool:
        status, _ = self._call("DELETE", f"/v2/orders/{urllib.parse.quote(broker_order_id)}")
        return status in (200, 204)

    def _client_id(self, broker_order_id: str) -> str | None:
        if broker_order_id not in self._client_ids:
            status, data = self._call("GET", f"/v2/orders/{urllib.parse.quote(broker_order_id)}")
            if status != 200:
                return None
            self._client_ids[broker_order_id] = str(data["client_order_id"])
        return self._client_ids[broker_order_id]

    def fills(self, now: datetime) -> list[BrokerFill]:
        """Every fill of the last 7 days up to `now` (the engine ignores ones it already recorded)."""
        after = date.fromordinal(now.astimezone(UTC).date().toordinal() - 7).isoformat()
        acts: list[dict[str, Any]] = []
        token = ""
        for _ in range(50):  # pages of 100
            q = {
                "after": after,
                "direction": "asc",
                "page_size": 100,
                **({"page_token": token} if token else {}),
            }
            status, data = self._call("GET", f"/v2/account/activities/FILL?{urllib.parse.urlencode(q)}")
            if status != 200:
                raise BrokerDisconnected(f"alpaca paper fills unavailable ({status})")
            page = list(data or [])
            acts += page
            if len(page) < 100:
                break
            token = str(page[-1]["id"])
        out = []
        for a in acts:
            at = _ts(a["transaction_time"])
            if at > now:
                continue
            cid = self._client_id(str(a["order_id"]))
            if cid is None:
                continue
            out.append(BrokerFill(str(a["id"]), str(a["order_id"]), cid, abs(float(a["qty"])),
                                  float(a["price"]), 0.0, at))  # fmt: skip
        return out

    def positions(self) -> dict[str, float]:
        status, data = self._call("GET", "/v2/positions")
        if status != 200:
            raise BrokerDisconnected(f"alpaca paper positions unavailable ({status})")
        out: dict[str, float] = {}
        for p in data or []:
            q = abs(float(p["qty"])) * (-1 if p.get("side") == "short" else 1)
            if abs(q) > 1e-9:
                out[security_of(p["symbol"])] = q
        return out

    def equity(self, now: datetime) -> float:
        status, data = self._call("GET", "/v2/account")
        if status != 200:
            raise BrokerDisconnected(f"alpaca paper account unavailable ({status})")
        return float(data["equity"])
