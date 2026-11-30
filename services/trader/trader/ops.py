"""Daily reconciliation and the kill-switch / disconnect drill (roadmap-0.3 §3.2 对账、演练; DP 7.07, 7.09; AC-83, AC-84).

reconcile(): after the close, the internal book (positions from our fills, open orders) is compared with what the
broker reports. Any difference -> a `mismatch` reconciliation and the kill switch (`reconciliation_mismatch`): no
automatic trading the next day until a person has looked and resumed.
drill(): runs the stop and the disconnect / recovery path on a PAPER account and reports each step: a manual stop
cancels open orders and refuses new ones; a lost connection stops the loop; nothing resumes on its own; a person
resumes. The drill never touches a real account.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from trader.broker import BrokerAdapter, BrokerDisconnected
from trader.controls import account, kill_active, resume, trigger_kill
from trader.core import Conn, audit, config, jsonb, new_id
from trader.engine import SYSTEM, _snapshot_positions, internal_positions, run_once


def reconcile(
    conn: Conn, account_id: str, broker: BrokerAdapter, session_date: date, now: datetime
) -> dict[str, Any]:
    tol = float(config()["reconciliation"]["qty_tolerance"])
    try:
        theirs = broker.positions()
    except BrokerDisconnected:
        theirs = None
    ours = internal_positions(conn, account_id)
    diffs: dict[str, Any] = {}
    if theirs is None:
        diffs["broker"] = "unreachable"
    else:
        for s in sorted(set(ours) | set(theirs)):
            a, b = ours.get(s, 0.0), theirs.get(s, 0.0)
            if abs(a - b) > tol:
                diffs[s] = {"internal": a, "broker": b}
        _snapshot_positions(conn, account_id, theirs, "broker", now)
    status = "mismatch" if diffs else "match"
    rid = new_id("rc")
    conn.execute(
        "insert into trading.reconciliations (recon_id, account_id, session_date, status, diffs, at) values (%s, %s, %s, %s::trading.recon_status, %s, %s)",
        (rid, account_id, session_date, status, jsonb(diffs), now),
    )
    audit(conn, account_id, SYSTEM, "reconciled", "reconciliation", rid, {"status": status, "diffs": diffs})
    if status == "mismatch" and kill_active(conn, account_id) is None:
        trigger_kill(conn, account_id, "reconciliation_mismatch", f"{len(diffs)} difference(s) with the broker", SYSTEM, None,
                     detail={"recon_id": rid}, at=now)  # fmt: skip
    return {"recon_id": rid, "status": status, "diffs": diffs}


def drill(conn: Conn, account_id: str, broker: Any, now: datetime, person: str) -> dict[str, Any]:
    """Kill-switch and disconnect drill on a paper account (the broker must be a PaperBroker)."""
    if account(conn, account_id)["kind"] != "paper" or getattr(broker, "kind", "") != "paper":
        raise ValueError("drills run on paper accounts only")
    steps: list[dict[str, Any]] = []
    open_before = conn.execute("select count(*) n from trading.orders where account_id = %s and status in ('pending_confirmation', 'submitted')",
                               (account_id,)).fetchone()  # fmt: skip
    trigger_kill(conn, account_id, "drill", "quarterly drill: manual stop", person, broker, at=now)
    still = conn.execute("select count(*) n from trading.orders where account_id = %s and status in ('pending_confirmation', 'submitted')",
                         (account_id,)).fetchone()  # fmt: skip
    steps.append({"step": "manual_stop", "open_before": int(open_before["n"]) if open_before else 0,
                  "open_after": int(still["n"]) if still else 0, "ok": bool(still and still["n"] == 0)})  # fmt: skip
    r = run_once(conn, account_id, broker, now)
    steps.append(
        {"step": "no_new_orders_while_stopped", "ok": r.kill_active and r.submitted == 0 and r.drafts == 0}
    )
    resume(conn, account_id, person, "drill: resume after the manual stop", at=now)
    broker.is_connected = False
    r = run_once(conn, account_id, broker, now)
    steps.append(
        {"step": "disconnect_stops", "ok": r.disconnected and kill_active(conn, account_id) is not None}
    )
    broker.is_connected = True
    r = run_once(conn, account_id, broker, now)
    steps.append(
        {
            "step": "reconnect_does_not_resume",
            "ok": r.kill_active and kill_active(conn, account_id) is not None,
        }
    )
    resume(conn, account_id, person, "drill: resume after the reconnect check", at=now)
    steps.append({"step": "person_resumes", "ok": kill_active(conn, account_id) is None})
    ok = all(s["ok"] for s in steps)
    audit(
        conn, account_id, person, "drill_completed", "broker_account", account_id, {"ok": ok, "steps": steps}
    )
    return {"ok": ok, "steps": steps}
