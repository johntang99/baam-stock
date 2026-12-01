"""Accounts, modes, risk limits and the kill switch (roadmap-0.3 §3.1-3.2, §0A.6; CLAUDE.md 交易执行; DP 7.03, 7.04,
7.06; AC-78, AC-82).

- Modes and limits change only through rows that name a researcher AND a different reviewer and their written
  sign-off (`signoff_ref`); the database refuses anything else. These functions are for people (the trader CLI);
  nothing in the service calls them on its own, and no code path sets real_orders.
- No mode row = off; no signed limits = nothing is sent (fail closed).
- The kill switch: a trigger (manual or automatic) cancels open orders, optionally flattens, and stops new orders;
  only a person resumes (the database refuses a `system` actor), with a note.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from trader.core import Conn, audit, jsonb, new_id

LIMIT_KEYS = ("max_order_notional", "max_position_notional", "max_gross_exposure", "max_daily_loss",
              "max_orders_per_day", "max_consecutive_rejects", "whitelist")  # fmt: skip


def create_paper_account(conn: Conn, label: str, actor: str) -> str:
    aid = new_id("acct")
    conn.execute(
        "insert into trading.broker_accounts (account_id, broker, kind, label, created_by) values (%s, 'paper', 'paper', %s, %s)",
        (aid, label, actor),
    )
    audit(conn, aid, actor, "account_created", "broker_account", aid, {"kind": "paper", "label": label})
    return aid


def account(conn: Conn, account_id: str) -> dict[str, Any]:
    r = conn.execute("select * from trading.broker_accounts where account_id = %s", (account_id,)).fetchone()
    if r is None:
        raise KeyError(account_id)
    return dict(r)


@dataclass(frozen=True)
class Mode:
    mode: str
    real_orders: bool
    mode_change_id: str | None


def current_mode(conn: Conn, account_id: str) -> Mode:
    r = conn.execute(
        "select mode::text m, real_orders, mode_change_id from trading.mode_changes where account_id = %s order by seq desc limit 1",
        (account_id,),
    ).fetchone()
    return (
        Mode("off", False, None) if r is None else Mode(r["m"], bool(r["real_orders"]), r["mode_change_id"])
    )


def change_mode(conn: Conn, account_id: str, mode: str, requested_by: str, approved_by: str, signoff_ref: str, note: str,
                real_orders: bool = False) -> str:  # fmt: skip
    """For people only. real_orders additionally needs a `real` account."""
    if real_orders and account(conn, account_id)["kind"] != "real":
        raise ValueError("real orders need a real broker account")
    mid = new_id("mc")
    conn.execute(
        """insert into trading.mode_changes (mode_change_id, account_id, mode, real_orders, requested_by, approved_by, signoff_ref, note)
           values (%s, %s, %s::trading.trading_mode, %s, %s, %s, %s, %s)""",
        (mid, account_id, mode, real_orders, requested_by, approved_by, signoff_ref, note),
    )
    audit(conn, account_id, approved_by, "mode_changed", "mode_change", mid,
          {"mode": mode, "real_orders": real_orders, "requested_by": requested_by, "signoff_ref": signoff_ref})  # fmt: skip
    return mid


def limits(conn: Conn, account_id: str) -> dict[str, Any] | None:
    r = conn.execute(
        "select risk_limits_id, version, limits from trading.risk_limits where account_id = %s order by version desc limit 1",
        (account_id,),
    ).fetchone()
    return None if r is None else dict(r["limits"]) | {"_version": r["version"], "_id": r["risk_limits_id"]}


def set_limits(conn: Conn, account_id: str, values: dict[str, Any], researcher: str, reviewer: str, signoff_ref: str,
               note: str) -> str:  # fmt: skip
    """For people only: a new signed version (raising a limit is a human decision, CLAUDE.md)."""
    missing = [k for k in LIMIT_KEYS if k not in values]
    if missing:
        raise ValueError(f"limits need {', '.join(missing)}")
    cur = limits(conn, account_id)
    rid = new_id("rl")
    conn.execute(
        """insert into trading.risk_limits (risk_limits_id, account_id, version, limits, signed_by_researcher, signed_by_reviewer,
               signoff_ref, note) values (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            rid,
            account_id,
            (cur["_version"] + 1) if cur else 1,
            jsonb(values),
            researcher,
            reviewer,
            signoff_ref,
            note,
        ),
    )
    audit(conn, account_id, reviewer, "risk_limits_set", "risk_limits", rid,
          {"previous": {k: v for k, v in (cur or {}).items() if not k.startswith("_")}, "limits": values, "researcher": researcher})  # fmt: skip
    return rid


def request_solo(
    conn: Conn, account_id: str, kind: str, payload: dict[str, Any], actor: str, note: str
) -> str:
    """Shadow phase (OQ-82): one person asks for a paper-account mode or limits change; they confirm it themselves
    24 hours or more later (`confirm_solo`). The database refuses solo sign-off on real accounts and real orders."""
    if account(conn, account_id)["kind"] != "paper":
        raise ValueError("solo review is for paper accounts only; a real account needs two different people")
    if kind == "mode" and payload.get("real_orders"):
        raise ValueError("real orders need two different people")
    if kind == "limits":
        missing = [k for k in LIMIT_KEYS if k not in payload["limits"]]
        if missing:
            raise ValueError(f"limits need {', '.join(missing)}")
    rid = new_id("ssr")
    conn.execute(
        "insert into trading.solo_signoff_requests (request_id, account_id, kind, payload, requested_by, note) values (%s, %s, %s::trading.solo_signoff_kind, %s, %s, %s)",
        (rid, account_id, kind, jsonb(payload), actor, note),
    )
    audit(conn, account_id, actor, "solo_requested", "solo_signoff_request", rid, {"kind": kind, **payload})
    return rid


def confirm_solo(conn: Conn, request_id: str, actor: str, note: str) -> str:
    """The same person confirms their own request (>= 24 h later; checked by the database). Recorded as solo."""
    r = conn.execute(
        "select * from trading.solo_signoff_requests where request_id = %s", (request_id,)
    ).fetchone()
    if r is None:
        raise ValueError("unknown solo request")
    if r["requested_by"] != actor:
        raise ValueError(
            "a solo request is confirmed by the person who made it; a second person signs normally"
        )
    ref = f"solo:{request_id}"
    p = r["payload"]
    if r["kind"] == "mode":
        return change_mode(conn, r["account_id"], p["mode"], actor, actor, ref, f"solo review: {note}")
    return set_limits(conn, r["account_id"], p["limits"], actor, actor, ref, f"solo review: {note}")


def decide_order(conn: Conn, order_id: str, decision: str, actor: str, note: str | None = None) -> str:
    """Step 7b: a person confirms or rejects one order draft (the database refuses a system actor)."""
    o = conn.execute(
        "select account_id, status::text s from trading.orders where order_id = %s", (order_id,)
    ).fetchone()
    if o is None or o["s"] != "pending_confirmation":
        raise ValueError("order is not waiting for confirmation")
    tid = new_id("tap")
    conn.execute(
        "insert into trading.trade_approvals (approval_id, order_id, decision, decided_by, note) values (%s, %s, %s::trading.approval_decision, %s, %s)",
        (tid, order_id, decision, actor, note),
    )
    audit(conn, o["account_id"], actor, f"order_{decision}ed", "order", order_id, {"note": note})
    return tid


def kill_active(conn: Conn, account_id: str) -> dict[str, Any] | None:
    r = conn.execute(
        "select * from trading.kill_switch_events where account_id = %s order by seq desc limit 1",
        (account_id,),
    ).fetchone()
    return dict(r) if r is not None and r["action"] == "trigger" else None


def trigger_kill(conn: Conn, account_id: str, source: str, reason: str, actor: str, broker: Any = None,
                 flatten: bool = False, detail: dict[str, Any] | None = None, at: datetime | None = None) -> str:  # fmt: skip
    """Stop: record the trigger, cancel every open order (at the broker too when it is reachable). `flatten` asks for
    closing orders on the next run (people decide that; automatic triggers never flatten)."""
    eid = new_id("ks")
    conn.execute(
        """insert into trading.kill_switch_events (event_id, account_id, action, source, reason, actor, flatten, detail, at)
           values (%s, %s, 'trigger', %s::trading.kill_source, %s, %s, %s, %s, coalesce(%s, now()))""",
        (eid, account_id, source, reason, actor, flatten, jsonb(detail or {}), at),
    )
    cancelled = []
    for o in conn.execute(
        "select order_id, broker_order_id, status::text s from trading.orders where account_id = %s and status in ('pending_confirmation', 'submitted')",
        (account_id,),
    ).fetchall():
        if o["s"] == "submitted" and broker is not None and o["broker_order_id"]:
            try:
                broker.cancel(o["broker_order_id"])
            except Exception:  # noqa: BLE001 — a disconnected broker: the order stays cancelled on our side, reconciliation checks it
                pass
        conn.execute(
            "update trading.orders set status = 'cancelled', updated_at = now() where order_id = %s",
            (o["order_id"],),
        )
        cancelled.append(o["order_id"])
    audit(conn, account_id, actor, "kill_switch_triggered", "kill_switch_event", eid,
          {"source": source, "reason": reason, "flatten": flatten, "cancelled": cancelled})  # fmt: skip
    return eid


def resume(conn: Conn, account_id: str, actor: str, note: str, at: datetime | None = None) -> str:
    """A person resumes after a stop (the database refuses a system actor)."""
    if kill_active(conn, account_id) is None:
        raise ValueError("the kill switch is not active")
    eid = new_id("ks")
    conn.execute(
        """insert into trading.kill_switch_events (event_id, account_id, action, source, reason, actor, at)
           values (%s, %s, 'resume', 'manual', %s, %s, coalesce(%s, now()))""",
        (eid, account_id, note, actor, at),
    )
    audit(conn, account_id, actor, "kill_switch_resumed", "kill_switch_event", eid, {"note": note})
    return eid
