"""Signal definitions and their lifecycle (contract-1.1 signal_definitions; roadmap-0.3 §2.2 ⑤, §0A.3; DP 6.02, 6.08;
AC-69, AC-75; OQ-76).

draft -> backtested (a passing backtest, sr.backtest.run) -> paper (a person starts the paper book; needs
`signals.paper_enabled`) -> pending_approval (researcher, database function: passing backtest, >= 63 paper sessions,
no deviation from the backtest, every pinned model still live) -> approved (a different reviewer) | rejected | retired.
A definition's content is frozen at insert; changing anything is a new version (`supersedes_definition_id`), whose
paper clock starts from zero. Approval only allows Phase 7 step 7a (reminders); nothing here trades.
"""

from __future__ import annotations

from typing import Any

from sr.config import load
from sr.db import Conn, jsonb
from sr.ids import new_id
from sr.signals.rules import validate
from sr.train.deploy import _call


def create_definition(
    conn: Conn,
    name: str,
    rules: dict[str, Any],
    input_model_version_ids: list[str],
    actor: str,
    cost_model_version: str = "cost-0.1",
    gate_config_version: str = "signal-0.1",
) -> str:
    validate(rules, list(load("signals")["allowed_targets"]))
    target = rules["entry"]["target"]
    for m in input_model_version_ids:
        r = conn.execute(
            "select target_id::text t from model_versions where model_version_id = %s", (m,)
        ).fetchone()
        if r is None or r["t"] != target:
            raise ValueError(f"{m} is not a {target} model")
    prev = conn.execute(
        "select signal_definition_id, version from signal_definitions where name = %s order by version desc limit 1",
        (name,),
    ).fetchone()
    did = new_id("sigdef")
    conn.execute(
        """insert into signal_definitions (signal_definition_id, name, version, rules, input_targets, input_model_version_ids,
               cost_model_version, gate_config_version, created_by, supersedes_definition_id)
           values (%s, %s, %s, %s, %s::target_id[], %s, %s, %s, %s, %s)""",
        (did, name, (prev["version"] + 1) if prev else 1, jsonb(rules), [target], input_model_version_ids,
         cost_model_version, gate_config_version, actor, prev["signal_definition_id"] if prev else None),
    )  # fmt: skip
    conn.execute(
        "insert into audit_log (audit_id, actor, action, object_type, object_id, detail) values (%s, %s, 'signal_defined', "
        "'signal_definition', %s, %s)",
        (
            new_id("alog"),
            actor,
            did,
            jsonb({"name": name, "supersedes": prev["signal_definition_id"] if prev else None}),
        ),
    )
    return did


def start_paper(conn: Conn, definition_id: str, actor: str) -> None:
    """backtested -> paper: the paper clock starts. Refused while `signals.paper_enabled` is false."""
    if not load("signals")["paper_enabled"]:
        raise PermissionError("signals.paper_enabled is false: paper trading is off (turned on by a person)")
    r = conn.execute(
        "select status from signal_definitions where signal_definition_id = %s", (definition_id,)
    ).fetchone()
    if r is None or r["status"] != "backtested":
        raise ValueError("only a backtested definition can start paper trading")
    conn.execute(
        "update signal_definitions set status = 'paper' where signal_definition_id = %s", (definition_id,)
    )
    conn.execute(
        "insert into audit_log (audit_id, actor, action, object_type, object_id, detail) values (%s, %s, 'signal_paper_started', "
        "'signal_definition', %s, '{}')",
        (new_id("alog"), actor, definition_id),
    )


def submit(conn: Conn, definition_id: str, backtest_run_id: str, actor: str, note: str | None = None) -> str:
    return str(
        _call(
            conn,
            actor,
            "researcher",
            "select signal_definition_submit(%s, %s, %s)",
            (definition_id, backtest_run_id, note),
        )
    )


def approve(conn: Conn, definition_id: str, actor: str, note: str) -> str:
    return str(
        _call(conn, actor, "reviewer", "select signal_definition_approve(%s, %s)", (definition_id, note))
    )


def set_status(conn: Conn, definition_id: str, status: str, actor: str, note: str) -> str:
    return str(
        _call(
            conn,
            actor,
            "reviewer",
            "select signal_definition_set_status(%s, %s, %s)",
            (definition_id, status, note),
        )
    )
