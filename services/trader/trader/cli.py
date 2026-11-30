"""trader CLI (DP 7.10). For people operating the trader host. Prints JSON.

  trader status --account ACCT            mode, kill switch, limits, open orders, positions, audit chain check
  trader kill --account ACCT --actor P --reason R [--flatten]
  trader resume --account ACCT --actor P --note N
  trader confirm|reject --order ORD --actor P [--note N]        (step 7b)
  trader verify-audit

Switching a mode or setting risk limits needs two people and a written sign-off (`mode` / `limits` with --actor,
--approved-by and --signoff). There is no option to turn real orders on, and there is no real broker in this
repository.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from trader.controls import (
    change_mode,
    current_mode,
    decide_order,
    kill_active,
    limits,
    resume,
    set_limits,
    trigger_kill,
)
from trader.core import connect, verify_chain


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trader")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("status", "kill", "resume", "mode", "limits"):
        p = sub.add_parser(name)
        p.add_argument("--account", required=True)
        p.add_argument("--actor")
        p.add_argument("--reason")
        p.add_argument("--note")
        p.add_argument("--flatten", action="store_true")
        p.add_argument("--set", dest="mode_value")
        p.add_argument("--approved-by")
        p.add_argument("--signoff")
        p.add_argument("--limits-json")
    for name in ("confirm", "reject"):
        p = sub.add_parser(name)
        p.add_argument("--order", required=True)
        p.add_argument("--actor", required=True)
        p.add_argument("--note")
    sub.add_parser("verify-audit")
    a = ap.parse_args(argv)
    conn = connect()
    try:
        out: dict[str, Any]
        if a.cmd == "status":
            m = current_mode(conn, a.account)
            out = {"mode": m.mode, "real_orders": m.real_orders, "kill_switch": kill_active(conn, a.account), "limits": limits(conn, a.account),
                   "open_orders": [dict(r) for r in conn.execute(
                       "select order_id, security_id, side, qty, status::text, session_date from trading.orders where account_id = %s "
                       "and status in ('pending_confirmation', 'submitted')", (a.account,)).fetchall()],
                   "audit_chain_broken_at": verify_chain(conn)}  # fmt: skip
        elif a.cmd == "kill":
            out = {"event_id": trigger_kill(conn, a.account, "manual", a.reason, a.actor, None, a.flatten)}
        elif a.cmd == "resume":
            out = {"event_id": resume(conn, a.account, a.actor, a.note)}
        elif a.cmd == "mode":
            out = {
                "mode_change_id": change_mode(
                    conn, a.account, a.mode_value, a.actor, a.approved_by, a.signoff, a.note
                )
            }
        elif a.cmd == "limits":
            out = {
                "risk_limits_id": set_limits(
                    conn, a.account, json.loads(a.limits_json), a.actor, a.approved_by, a.signoff, a.note
                )
            }
        elif a.cmd in ("confirm", "reject"):
            try:
                out = {"approval_id": decide_order(conn, a.order, a.cmd, a.actor, a.note)}
            except ValueError as e:
                print(str(e), file=sys.stderr)
                return 2
        else:
            out = {"audit_chain_broken_at": verify_chain(conn)}
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
