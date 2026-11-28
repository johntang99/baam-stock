"""Alerts (DP 2.11; DC alerts; AC-36; OQ-65): one open alert per (kind, ref, severity); escalation opens a second,
more severe alert (the first stays as the record); recovery resolves every open alert of that kind and ref.
Acknowledging is a page action (`ack_alert`, who and when are kept)."""

from __future__ import annotations

from datetime import datetime

from sr.db import Conn
from sr.ids import new_id
from sr.ops.notify import Alert, Notifier, should_notify


def open_alert(
    conn: Conn,
    kind: str,
    ref: str | None,
    severity: str,
    message: str,
    now: datetime,
    notifier: Notifier | None = None,
) -> tuple[str, bool]:
    row = conn.execute(
        """select alert_id from alerts where kind = %s::alert_kind and ref is not distinct from %s
              and severity = %s::alert_severity and resolved_at is null limit 1""",
        (kind, ref, severity),
    ).fetchone()
    if row is not None:
        return row["alert_id"], False
    aid = new_id("alert")
    conn.execute(
        """insert into alerts (alert_id, severity, kind, ref, opened_at, message)
           values (%s, %s::alert_severity, %s::alert_kind, %s, %s, %s)""",
        (aid, severity, kind, ref, now, message[:1000]),
    )
    if notifier is not None and should_notify(severity):
        notifier.send(Alert(aid, severity, kind, ref, message))
    return aid, True


def resolve_alerts(conn: Conn, kind: str, ref: str | None, now: datetime) -> int:
    rows = conn.execute(
        """update alerts set resolved_at = %s where kind = %s::alert_kind and ref is not distinct from %s
              and resolved_at is null returning alert_id""",
        (now, kind, ref),
    ).fetchall()
    return len(rows)
