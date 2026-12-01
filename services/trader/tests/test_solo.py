"""Solo review for the shadow phase (contract-1.3, migration 0019, OQ-82): one person may sign a PAPER account's mode or
limits after 24 hours, recorded as solo; real accounts and real orders still need two different people, and a real
account skips anything approved solo. SYNTHETIC data (虚构), paper only."""

import psycopg
import pytest
from conftest import add_signal
from test_trader import D1, LIMITS

from trader.controls import confirm_solo, create_paper_account, current_mode, limits, request_solo
from trader.engine import _signals


def _age(conn, rid: str, hours: float) -> None:  # type: ignore[no-untyped-def]
    """Test-only time travel: requests are append-only, so a superuser moves one back in time."""
    conn.execute("alter table trading.solo_signoff_requests disable trigger solo_signoff_requests_guard")
    conn.execute("update trading.solo_signoff_requests set requested_at = now() - make_interval(hours => %s) "
                 "where request_id = %s", (hours, rid))  # fmt: skip
    conn.execute("alter table trading.solo_signoff_requests enable trigger solo_signoff_requests_guard")


def _real(conn) -> str:  # type: ignore[no-untyped-def]
    conn.execute("insert into trading.broker_accounts (account_id, broker, kind, label, credentials_ref, created_by) values "
                 "('acct_real', 'tbd', 'real', 'real (not configured)', 'vault:trader/broker', 'ops')")  # fmt: skip
    return "acct_real"


def test_solo_mode_change_waits_24_hours_and_is_recorded_as_solo(conn, research) -> None:  # type: ignore[no-untyped-def]
    acct = create_paper_account(conn, "paper SYNTHETIC", "ops")
    rid = request_solo(
        conn, acct, "mode", {"mode": "alerts_7a", "real_orders": False}, "u_me", "start reminders"
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="only after"):
        confirm_solo(conn, rid, "u_me", "next day")
    assert current_mode(conn, acct).mode == "off"
    with pytest.raises(ValueError, match="person who made it"):
        confirm_solo(conn, rid, "u_other", "x")
    _age(conn, rid, 25)
    mid = confirm_solo(conn, rid, "u_me", "checked again")
    row = conn.execute("select * from trading.mode_changes where mode_change_id = %s", (mid,)).fetchone()
    assert row["requested_by"] == row["approved_by"] == "u_me" and row["signoff_ref"] == f"solo:{rid}"
    assert row["note"].startswith("solo review:") and current_mode(conn, acct).mode == "alerts_7a"
    with pytest.raises(psycopg.errors.CheckViolation, match="already used"):
        confirm_solo(conn, rid, "u_me", "again")


def test_solo_limits_must_match_the_request(conn, research) -> None:  # type: ignore[no-untyped-def]
    acct = create_paper_account(conn, "paper SYNTHETIC", "ops")
    rid = request_solo(conn, acct, "limits", {"limits": LIMITS}, "u_me", "paper limits v1")
    _age(conn, rid, 30)
    bigger = LIMITS | {"max_order_notional": 999_999}
    with pytest.raises(psycopg.errors.CheckViolation, match="matching solo request"):
        conn.execute("""insert into trading.risk_limits (risk_limits_id, account_id, version, limits, signed_by_researcher,
                        signed_by_reviewer, signoff_ref, note) values ('rl_x', %s, 1, %s, 'u_me', 'u_me', %s, 'x')""",
                     (acct, psycopg.types.json.Jsonb(bigger), f"solo:{rid}"))  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation, match="matching solo request"):  # no request at all
        conn.execute("""insert into trading.risk_limits (risk_limits_id, account_id, version, limits, signed_by_researcher,
                        signed_by_reviewer, signoff_ref, note) values ('rl_y', %s, 1, %s, 'u_me', 'u_me', 'my own ok', 'x')""",
                     (acct, psycopg.types.json.Jsonb(LIMITS)))  # fmt: skip
    confirm_solo(conn, rid, "u_me", "ok")
    assert limits(conn, acct)["max_order_notional"] == LIMITS["max_order_notional"]


def test_real_accounts_and_real_orders_still_need_two_people(conn, research) -> None:  # type: ignore[no-untyped-def]
    real = _real(conn)
    with pytest.raises(ValueError, match="paper accounts only"):
        request_solo(conn, real, "mode", {"mode": "alerts_7a", "real_orders": False}, "u_me", "x")
    paper = create_paper_account(conn, "paper SYNTHETIC", "ops")
    with pytest.raises(ValueError, match="two different people"):
        request_solo(conn, paper, "mode", {"mode": "auto_7c", "real_orders": True}, "u_me", "x")
    # even a hand-written matured request cannot carry a real account through the database
    conn.execute("""insert into trading.solo_signoff_requests (request_id, account_id, kind, payload, requested_by, note, requested_at)
                    values ('ssr_r', %s, 'mode', '{"mode": "alerts_7a", "real_orders": false}', 'u_me', 'x', now() - interval '2 days')""",
                 (real,))  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation, match="real account needs two different people"):
        conn.execute("""insert into trading.mode_changes (mode_change_id, account_id, mode, real_orders, requested_by, approved_by,
                        signoff_ref, note) values ('mc_r', %s, 'alerts_7a', false, 'u_me', 'u_me', 'solo:ssr_r', 'x')""", (real,))  # fmt: skip
    # two different people keep working as before
    conn.execute("""insert into trading.mode_changes (mode_change_id, account_id, mode, real_orders, requested_by, approved_by,
                    signoff_ref, note) values ('mc_ok', %s, 'alerts_7a', false, 'u_res', 'u_rev', 'signoff/x', 'x')""", (real,))  # fmt: skip


def test_a_real_account_skips_signals_approved_solo(conn, research) -> None:  # type: ignore[no-untyped-def]
    add_signal(conn, "sig_a", "sec_nvda", D1)
    paper = create_paper_account(conn, "paper SYNTHETIC", "ops")
    real = _real(conn)
    assert [s["signal_id"] for s in _signals(conn, paper, D1)] == ["sig_a"]
    assert [s["signal_id"] for s in _signals(conn, real, D1)] == ["sig_a"]
    conn.execute("""insert into solo_reviews (solo_review_id, object_type, object_id, actor, submitted_at, note)
                    values ('srv_1', 'model_version', 'mdl_t', 'u_me', now() - interval '25 hours', 'SYNTHETIC')""")
    assert [s["signal_id"] for s in _signals(conn, paper, D1)] == ["sig_a"]  # paper: allowed
    assert _signals(conn, real, D1) == []  # real money: needs two people
