"""Alpaca paper adapter (OQ-81) against a fake HTTP layer: no network, no credentials. Real orders stay impossible."""

from __future__ import annotations

import inspect
from datetime import UTC, date, datetime
from typing import Any

import pytest

from trader import alpaca, broker, engine
from trader.alpaca import AlpacaPaperBroker
from trader.broker import BrokerDisconnected, BrokerOrder, BrokerRejected, RealOrdersDisabled

D = date(2026, 12, 1)


class Fake:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.routes: dict[tuple[str, str], tuple[int, Any]] = {}

    def __call__(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
        self.calls.append((method, path, body))
        for (m, prefix), resp in self.routes.items():
            if m == method and path.startswith(prefix):
                return resp
        return 404, {"message": "not found"}


def make(fake: Fake) -> AlpacaPaperBroker:
    return AlpacaPaperBroker(http=fake, today=lambda: D)


def test_only_the_paper_endpoint_exists() -> None:
    assert alpaca.PAPER_URL == "https://paper-api.alpaca.markets"
    src = inspect.getsource(alpaca)
    assert "://api.alpaca.markets" not in src  # the live URL appears nowhere
    assert AlpacaPaperBroker.kind == "paper"


def test_missing_credentials_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(alpaca.KEY_ENV, raising=False)
    monkeypatch.delenv(alpaca.SECRET_ENV, raising=False)
    with pytest.raises(BrokerDisconnected):
        AlpacaPaperBroker()


def test_submit_sends_a_whole_share_market_on_close_order() -> None:
    f = Fake()
    f.routes[("POST", "/v2/orders")] = (200, {"id": "b1", "client_order_id": "c1"})
    bid = make(f).submit(BrokerOrder("c1", "sec_nvda", "buy", 12.0, D))
    assert bid == "b1"
    assert f.calls[-1][2] == {"symbol": "NVDA", "qty": "12", "side": "buy", "type": "market",
                              "time_in_force": "cls", "client_order_id": "c1"}  # fmt: skip


def test_submit_refuses_fractions_other_sessions_and_broker_rejects() -> None:
    f = Fake()
    b = make(f)
    with pytest.raises(BrokerRejected):
        b.submit(BrokerOrder("c1", "sec_nvda", "buy", 1.5, D))
    with pytest.raises(BrokerRejected):
        b.submit(BrokerOrder("c1", "sec_nvda", "buy", 1.0, date(2026, 12, 2)))
    assert f.calls == []  # nothing was sent
    f.routes[("POST", "/v2/orders")] = (403, {"message": "insufficient buying power"})
    with pytest.raises(BrokerRejected, match="insufficient"):
        b.submit(BrokerOrder("c1", "sec_nvda", "buy", 1.0, D))


def test_outages_and_bad_credentials_count_as_disconnected() -> None:
    f = Fake()
    f.routes[("GET", "/v2/account")] = (401, {"message": "unauthorized"})
    f.routes[("GET", "/v2/clock")] = (503, None)
    b = make(f)
    with pytest.raises(BrokerDisconnected):
        b.equity(datetime(2026, 12, 1, 22, tzinfo=UTC))
    assert b.connected() is False


def test_fills_map_to_our_orders_page_and_ignore_the_future() -> None:
    f = Fake()
    page1 = [{"id": f"a{i}", "order_id": "b1", "qty": "1", "price": "100.5",
              "transaction_time": "2026-12-01T21:00:00Z"} for i in range(100)]  # fmt: skip
    page2 = [{"id": "z1", "order_id": "b2", "qty": "-3", "price": "50", "transaction_time": "2026-12-01T21:00:01Z"},
             {"id": "z2", "order_id": "b1", "qty": "1", "price": "101", "transaction_time": "2026-12-02T21:00:00Z"}]  # fmt: skip
    pages = iter([(200, page1), (200, page2)])
    f.routes[("GET", "/v2/orders/b2")] = (200, {"client_order_id": "c2"})
    b = make(f)
    b._client_ids["b1"] = "c1"

    def http(method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.startswith("/v2/account/activities/FILL"):
            f.calls.append((method, path, body))
            return next(pages)
        return f(method, path, body)

    b.http = http
    out = b.fills(datetime(2026, 12, 1, 22, tzinfo=UTC))
    assert len(out) == 101  # z2 is after `now`
    assert out[-1].client_order_id == "c2" and out[-1].qty == 3 and out[-1].fee == 0
    assert "page_token=a99" in f.calls[-2][1] or any("page_token=a99" in c[1] for c in f.calls)


def test_positions_sign_shorts() -> None:
    f = Fake()
    f.routes[("GET", "/v2/positions")] = (200, [{"symbol": "NVDA", "qty": "10", "side": "long"},
                                                {"symbol": "SOXX", "qty": "-4", "side": "short"}])  # fmt: skip
    assert make(f).positions() == {"sec_nvda": 10.0, "sec_soxx": -4.0}


def test_broker_choice_has_no_real_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(broker.BROKER_ENV, raising=False)
    assert broker.broker_name() == "paper"
    assert isinstance(broker.make_broker(lambda s, d: None), broker.PaperBroker)
    for name in ("real", "alpaca", "alpaca_live"):
        monkeypatch.setenv(broker.BROKER_ENV, name)
        with pytest.raises(RealOrdersDisabled):
            broker.broker_name()
    monkeypatch.setenv(broker.BROKER_ENV, "alpaca_paper")
    monkeypatch.setenv(alpaca.KEY_ENV, "PKTEST")
    monkeypatch.setenv(alpaca.SECRET_ENV, "x")
    assert isinstance(broker.make_broker(lambda s, d: None), AlpacaPaperBroker)


def test_alpaca_paper_sizes_in_whole_shares(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(broker.BROKER_ENV, raising=False)
    assert engine._qty(1000.0, 300.0) == pytest.approx(3.333333)
    monkeypatch.setenv(broker.BROKER_ENV, "alpaca_paper")
    assert engine._qty(1000.0, 300.0) == 3.0
    assert engine._qty(100.0, 300.0) == 0.0  # too small: no leg
