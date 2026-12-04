"""Phase 7 trader service (contract-1.2 schema trading; DP 7.01-7.10; AC-77..AC-85; roadmap-0.3 §3; CLAUDE.md 交易执行;
OQ-77). PAPER broker only; SYNTHETIC research side (虚构). No real broker, no credentials, no real orders."""

import json
import os
from datetime import date

import psycopg
import pytest
from conftest import (
    add_signal,
    at,
    price_of,
)  # the trader tests' own conftest (not the research `tests` package)

from trader.broker import PaperBroker, RealBroker, RealOrdersDisabled
from trader.controls import (
    change_mode,
    create_paper_account,
    current_mode,
    decide_order,
    kill_active,
    resume,
    set_limits,
    trigger_kill,
)
from trader.core import audit, verify_chain
from trader.engine import run_once
from trader.ops import drill, reconcile

LIMITS = {"max_order_notional": 50_000, "max_position_notional": 60_000, "max_gross_exposure": 200_000, "max_daily_loss": 20_000,
          "max_orders_per_day": 10, "max_consecutive_rejects": 3, "whitelist": ["sec_nvda", "sec_amd", "sec_soxx"]}  # fmt: skip
D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


def broker() -> PaperBroker:
    return PaperBroker(price=lambda s, d: price_of(s, d), cash=1_000_000.0)


def setup(conn, mode: str = "auto_7c", limits: dict | None = LIMITS) -> str:  # type: ignore[no-untyped-def,type-arg]
    acct = create_paper_account(conn, "paper SYNTHETIC", "ops")
    if limits is not None:
        set_limits(conn, acct, limits, "u_res", "u_rev", "signoff/2026-12-01/limits-v1", "SYNTHETIC limits")
    if mode != "off":
        change_mode(conn, acct, mode, "u_res", "u_rev", "signoff/2026-12-01/mode", "SYNTHETIC")
    return acct


def orders(conn, acct: str) -> list[dict]:  # type: ignore[no-untyped-def,type-arg]
    return [
        dict(r)
        for r in conn.execute(
            "select *, status::text st, side::text sd from trading.orders where account_id = %s order by client_order_id",
            (acct,),
        ).fetchall()
    ]


# ---------------------------------------------------------------- AC-77 separation and audit
def test_ac77_trader_reads_research_and_writes_only_trading(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    with conn.transaction():
        conn.execute("set local role trader_service")
        assert (
            conn.execute("select count(*) n from signals").fetchone()["n"] == 1
        )  # reads the published signal
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("update signals set state = 'filled'")
    with conn.transaction():
        conn.execute("set local role trader_service")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("insert into model_deployments (deployment_id) values ('dep_x')")
    with conn.transaction():
        conn.execute("set local role trader_service")
        audit(conn, None, "system:trader", "probe", "x", "y")  # its own schema: allowed
    with conn.transaction():
        conn.execute("set local role authenticated")  # research web role: no access to trading at all
        conn.execute(
            "select set_config('request.jwt.claims', %s, true)",
            (json.dumps({"sub": "a", "app_metadata": {"app_role": "admin"}}),),
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select count(*) from trading.orders")


def test_ac77_audit_is_an_append_only_hash_chain(conn, research) -> None:  # type: ignore[no-untyped-def]
    acct = setup(conn)
    for i in range(5):
        audit(conn, acct, "u_res", "probe", "x", f"o{i}", {"i": i})
    assert verify_chain(conn) is None
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update trading.audit_events set actor = 'x'")
    conn.execute(
        "alter table trading.audit_events disable trigger audit_events_guard"
    )  # a tamperer with superuser rights
    conn.execute("update trading.audit_events set detail = '{\"i\": 99}' where object_id = 'o2'")
    conn.execute("alter table trading.audit_events enable trigger audit_events_guard")
    broken = verify_chain(conn)
    seq = conn.execute("select seq from trading.audit_events where object_id = 'o2'").fetchone()["seq"]
    assert broken == seq  # the edit is detected


# ---------------------------------------------------------------- AC-78 modes: off by default, two people, real orders off
def test_ac78_off_by_default_and_switched_only_by_two_people(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn, mode="off")
    assert current_mode(conn, acct).mode == "off"
    r = run_once(conn, acct, broker(), at(D2, 10))
    assert r.mode == "off" and r.reminders == r.drafts == r.submitted == 0 and orders(conn, acct) == []
    with pytest.raises(psycopg.errors.CheckViolation):
        change_mode(conn, acct, "auto_7c", "u_res", "u_res", "signoff/x", "one person")
    with pytest.raises(psycopg.errors.CheckViolation):
        change_mode(conn, acct, "auto_7c", "u_res", "u_rev", "  ", "no sign-off")
    with pytest.raises(ValueError, match="real broker account"):
        change_mode(conn, acct, "auto_7c", "u_res", "u_rev", "signoff/x", "x", real_orders=True)
    with pytest.raises(
        psycopg.errors.CheckViolation
    ):  # the same rule in the database, even for a direct insert
        conn.execute("""insert into trading.mode_changes (mode_change_id, account_id, mode, real_orders, requested_by, approved_by, signoff_ref, note)
                        values ('mc_x', %s, 'alerts_7a', true, 'a', 'b', 's', 'n')""", (acct,))  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation):  # limits need two different signers too
        set_limits(conn, acct, LIMITS, "u_res", "u_res", "signoff/x", "x")


def test_ac85_real_orders_are_off(conn, research, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(RealOrdersDisabled):
        RealBroker()
    with pytest.raises(
        psycopg.errors.CheckViolation
    ):  # a secret-looking credentials_ref is refused (only a secret's name)
        conn.execute("insert into trading.broker_accounts (account_id, broker, kind, label, credentials_ref, created_by) values "
                     "('acct_r', 'x', 'real', 'r', 'AbCdEfGhIjKlMnOpQrStUvWxYz0123456789', 'ops')")  # fmt: skip
    conn.execute("insert into trading.broker_accounts (account_id, broker, kind, label, credentials_ref, created_by) values "
                 "('acct_real', 'tbd', 'real', 'real (not configured)', 'vault:trader/broker', 'ops')")  # fmt: skip
    monkeypatch.setenv(
        "TRADER_REAL_ORDERS", "1"
    )  # even with the flag, no signed real mode and no real adapter: refused
    with pytest.raises(RealOrdersDisabled):
        run_once(conn, "acct_real", broker(), at(D2, 10))
    from trader.core import config

    assert config()["real_orders_env"] == "TRADER_REAL_ORDERS" and os.environ.get("TRADER_REAL_ORDERS") == "1"
    import inspect

    import trader.controls
    import trader.engine
    import trader.ops

    for mod in (
        trader.engine,
        trader.ops,
        trader.controls,
    ):  # nothing in the service writes a mode change on its own
        src = inspect.getsource(mod)
        assert "real_orders=True" not in src and "real_orders = true" not in src.lower().replace(
            "not real_orders", ""
        )


# ---------------------------------------------------------------- AC-79 step 7a
def test_ac79_reminders_only_for_approved_definitions(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    add_signal(conn, "sig_b", "sec_amd", D1, definition="sigdef_draft")  # not approved: ignored
    acct = setup(conn, mode="alerts_7a")
    r = run_once(conn, acct, broker(), at(D2, 10))
    assert r.reminders == 1 and orders(conn, acct) == []
    rem = conn.execute("select * from trading.reminders where account_id = %s", (acct,)).fetchone()
    p = rem["payload"]
    assert (
        rem["signal_id"] == "sig_a"
        and p["direction"] == "long"
        and p["size_pct"] == 2.0
        and p["stop_rel_pp"] == -4.5
    )
    assert {lg["leg"] for lg in p["legs"]} == {"stock", "hedge"} and "the system places no orders" in p[
        "note"
    ]
    assert run_once(conn, acct, broker(), at(D2, 11)).reminders == 0  # once per signal


# ---------------------------------------------------------------- AC-80 step 7b
def test_ac80_each_order_waits_for_a_person(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    add_signal(conn, "sig_b", "sec_amd", D1, direction="short")
    acct = setup(conn, mode="confirm_7b")
    b = broker()
    r = run_once(conn, acct, b, at(D2, 10))
    os_ = orders(conn, acct)
    assert r.drafts == 4 and {o["st"] for o in os_} == {"pending_confirmation"} and b.open == {}
    nv = [o for o in os_ if o["signal_id"] == "sig_a"]
    stock = next(o for o in nv if o["security_id"] == "sec_nvda")
    hedge = next(o for o in nv if o["security_id"] == "sec_soxx")
    assert (
        stock["sd"] == "buy" and hedge["sd"] == "sell" and stock["session_date"] == D2
    )  # next session's close
    assert float(stock["qty"]) == pytest.approx(0.02 * 1_000_000 / price_of("sec_nvda", D1), rel=1e-6)
    with pytest.raises(psycopg.errors.CheckViolation):
        decide_order(conn, stock["order_id"], "confirm", "system:trader")  # never the system
    decide_order(conn, stock["order_id"], "confirm", "u_trader", "ok")
    decide_order(conn, hedge["order_id"], "confirm", "u_trader", "ok")
    amd = [o for o in os_ if o["signal_id"] == "sig_b"]
    decide_order(conn, amd[0]["order_id"], "reject", "u_trader", "not today")
    r = run_once(conn, acct, b, at(D2, 11))
    st = {o["order_id"]: o["st"] for o in orders(conn, acct)}
    assert (
        st[stock["order_id"]] == st[hedge["order_id"]] == "submitted"
        and st[amd[0]["order_id"]] == "rejected_by_person"
    )
    r = run_once(
        conn, acct, b, at(D2, 15, 50)
    )  # after the 15:45 cutoff, before the close: the undecided draft expires
    st = {o["order_id"]: o["st"] for o in orders(conn, acct)}
    assert r.expired == 1 and st[amd[1]["order_id"]] == "expired"
    r = run_once(conn, acct, b, at(D3, 9))  # after D2's close: fills at the official close
    assert r.fills == 2
    f = conn.execute(
        "select f.price, o.security_id from trading.fills f join trading.orders o using (order_id) where o.security_id = 'sec_nvda'"
    ).fetchone()
    assert float(f["price"]) == pytest.approx(price_of("sec_nvda", D2))
    pos = {r["security_id"]: float(r["qty"]) for r in conn.execute(
        "select distinct on (security_id) security_id, qty from trading.positions where account_id = %s and source = 'internal' order by security_id, as_of desc", (acct,)).fetchall()}  # fmt: skip
    assert pos["sec_nvda"] > 0 and pos["sec_soxx"] < 0


# ---------------------------------------------------------------- AC-81 step 7c and risk
def test_ac81_auto_orders_inside_signed_limits(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn, limits=LIMITS | {"whitelist": ["sec_nvda"]})  # the hedge ETF is not whitelisted here
    b = broker()
    r = run_once(conn, acct, b, at(D2, 10))
    st = {o["security_id"]: o for o in orders(conn, acct)}
    assert st["sec_nvda"]["st"] == "submitted" and st["sec_soxx"]["st"] == "risk_rejected"
    assert (
        "not_whitelisted" in st["sec_soxx"]["risk_check"]["reasons"]
        and r.submitted == 1
        and r.risk_rejected == 1
    )
    # no signed limits: nothing is sent
    add_signal(conn, "sig_c", "sec_amd", D1)
    acct2 = setup(conn, limits=None)
    run_once(conn, acct2, broker(), at(D2, 10))
    assert {tuple(o["risk_check"]["reasons"]) for o in orders(conn, acct2)} == {("no_signed_risk_limits",)}
    # size, cutoff, drift: each reason is written
    acct3 = setup(conn, limits=LIMITS | {"max_order_notional": 10_000})
    run_once(conn, acct3, broker(), at(D2, 15, 50))  # after the 15:45 cutoff
    rs = [set(o["risk_check"]["reasons"]) for o in orders(conn, acct3)]
    assert all({"order_notional_over_limit", "outside_session_or_after_cutoff"} <= x for x in rs)
    conn.execute(
        "insert into alerts (alert_id, severity, kind, ref, opened_at, message) values ('al_d', 'warning', 'drift', 'close_5d|mdl_t', now(), 'SYNTHETIC')"
    )
    add_signal(conn, "sig_e", "sec_nvda", D2)
    acct4 = setup(conn)
    run_once(conn, acct4, broker(), at(D3, 10))
    assert any(
        "drift_alert" in o["risk_check"]["reasons"] for o in orders(conn, acct4) if o["signal_id"] == "sig_e"
    )


def test_ac81_exits_close_what_the_entry_filled_even_when_paused(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn)
    b = broker()
    run_once(conn, acct, b, at(D2, 10))
    run_once(conn, acct, b, at(D3, 9))  # fills
    conn.execute(
        "update model_deployments set state = 'rolled_back', rollback_reason = 'SYNTHETIC' where deployment_id = 'dep_t'"
    )  # model not live
    add_signal(
        conn,
        "sig_x",
        "sec_nvda",
        D2,
        action="exit",
        direction="long",
        reasons={"exit": "max_hold", "entry_signal_id": "sig_a"},
    )
    r = run_once(conn, acct, b, at(D3, 10))
    ex = [o for o in orders(conn, acct) if o["signal_id"] == "sig_x"]
    assert r.submitted == 2 and {o["st"] for o in ex} == {
        "submitted"
    }  # exits are never blocked by preconditions
    assert {(o["security_id"], o["sd"]) for o in ex} == {("sec_nvda", "sell"), ("sec_soxx", "buy")}
    run_once(conn, acct, b, at(date(2026, 12, 4), 9))
    assert b.positions() == {}


# ---------------------------------------------------------------- AC-82 kill switch
def test_ac82_kill_switch_manual_and_automatic(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn)
    b = broker()
    run_once(conn, acct, b, at(D2, 10))
    assert len(b.open) == 2
    trigger_kill(conn, acct, "manual", "SYNTHETIC: stop", "u_trader", b, at=at(D2, 10, 30))
    assert b.open == {} and {o["st"] for o in orders(conn, acct)} == {"cancelled"}
    add_signal(conn, "sig_b", "sec_amd", D1)
    r = run_once(conn, acct, b, at(D2, 11))
    assert r.kill_active and r.submitted == 0 and len(orders(conn, acct)) == 2  # nothing new while stopped
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("insert into trading.kill_switch_events (event_id, account_id, action, source, reason, actor) values "
                     "('ks_x', %s, 'resume', 'manual', 'auto', 'system:trader')", (acct,))  # fmt: skip
    resume(conn, acct, "u_rev", "SYNTHETIC: checked, resume", at=at(D2, 12))
    assert kill_active(conn, acct) is None
    # automatic: consecutive broker rejects
    b.reject_next = 10
    add_signal(conn, "sig_c", "sec_nvda", D2)
    add_signal(conn, "sig_d", "sec_amd", D2, direction="short")
    run_once(conn, acct, b, at(D3, 10))
    r = run_once(conn, acct, b, at(D3, 10, 30))
    k = kill_active(conn, acct)
    assert k is not None and k["source"] == "consecutive_rejects" and "consecutive_rejects" in r.auto_stops
    resume(conn, acct, "u_rev", "SYNTHETIC", at=at(D3, 11))
    # automatic: the day's loss
    b.reject_next = 0
    b.cash -= 25_000  # SYNTHETIC: a loss bigger than max_daily_loss shows up in the latest mark
    r = run_once(conn, acct, b, at(date(2026, 12, 4), 10))
    assert kill_active(conn, acct)["source"] == "daily_loss" and "daily_loss" in r.auto_stops


# ---------------------------------------------------------------- AC-83 reconciliation
def test_ac83_reconciliation_mismatch_stops_the_next_day(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn)
    b = broker()
    run_once(conn, acct, b, at(D2, 10))
    run_once(conn, acct, b, at(D3, 9))
    ok = reconcile(conn, acct, b, D2, at(D3, 9, 5))
    assert ok["status"] == "match" and kill_active(conn, acct) is None
    b.held["sec_nvda"] += 5  # SYNTHETIC: the broker reports a different position
    bad = reconcile(conn, acct, b, D3, at(D3, 17))
    assert bad["status"] == "mismatch" and "sec_nvda" in bad["diffs"]
    assert kill_active(conn, acct)["source"] == "reconciliation_mismatch"
    add_signal(conn, "sig_b", "sec_amd", D3)
    r = run_once(conn, acct, b, at(date(2026, 12, 4), 10))
    assert r.kill_active and r.submitted == 0


# ---------------------------------------------------------------- AC-84 drill
def test_ac84_kill_switch_and_disconnect_drill(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    acct = setup(conn)
    b = broker()
    run_once(conn, acct, b, at(D2, 10))
    rep = drill(conn, acct, b, at(D2, 11), "u_ops")
    assert rep["ok"], rep["steps"]
    assert [s["step"] for s in rep["steps"]] == ["manual_stop", "no_new_orders_while_stopped", "disconnect_stops",
                                                 "reconnect_does_not_resume", "person_resumes"]  # fmt: skip
    srcs = [
        r["source"]
        for r in conn.execute(
            "select source::text source from trading.kill_switch_events where account_id = %s and action = 'trigger' order by at",
            (acct,),
        ).fetchall()
    ]
    assert srcs == ["drill", "broker_disconnect"]
    assert verify_chain(conn) is None
    with pytest.raises(ValueError, match="paper accounts only"):
        drill(conn, acct, type("X", (), {"kind": "real"})(), at(D2, 11), "u_ops")
