"""Config, database connection, calendar helpers, ids and the audit hash chain (DP 7.01, 7.08)."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import psycopg
import yaml
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ET = ZoneInfo("America/New_York")
Conn = psycopg.Connection[dict[str, Any]]


@cache
def config() -> dict[str, Any]:
    p = Path(__file__).resolve().parent.parent / "config" / "trader.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def connect(url: str | None = None) -> Conn:
    dsn = url or os.environ.get(str(config()["database_url_env"]))
    if not dsn:
        raise RuntimeError(f"no database URL: set {config()['database_url_env']} (role trader_service)")
    return psycopg.connect(dsn, autocommit=True, row_factory=dict_row)


def new_id(prefix: str) -> str:
    return f"{prefix}_{os.urandom(10).hex()}"


@cache
def _cal() -> Any:
    return xcals.get_calendar("XNYS", start="2016-01-04", end="2028-12-29")


def is_session(d: date) -> bool:
    return bool(_cal().is_session(d))


def next_session(d: date) -> date:
    x = d + timedelta(days=1)
    while not is_session(x):
        x += timedelta(days=1)
    return x


def previous_session(d: date) -> date:
    x = d - timedelta(days=1)
    while not is_session(x):
        x -= timedelta(days=1)
    return x


def session_close(d: date) -> datetime:
    return _cal().session_close(d).to_pydatetime().astimezone(UTC)  # type: ignore[no-any-return]


def cutoff(d: date) -> datetime:
    h, m = str(config()["moc_cutoff_et"]).split(":")
    c = datetime.combine(d, time(int(h), int(m)), tzinfo=ET).astimezone(UTC)
    return min(c, session_close(d) - timedelta(minutes=10))  # half days close early


def jsonb(v: Any) -> Jsonb:
    return Jsonb(v)


def audit(conn: Conn, account_id: str | None, actor: str, action: str, object_type: str, object_id: str,
          detail: dict[str, Any] | None = None) -> str:  # fmt: skip
    aid = new_id("tae")
    conn.execute(
        """insert into trading.audit_events (audit_id, account_id, actor, action, object_type, object_id, detail, prev_hash, hash)
           values (%s, %s, %s, %s, %s, %s, %s, '', %s)""",
        (
            aid,
            account_id,
            actor,
            action,
            object_type,
            object_id,
            jsonb(detail or {}),
            aid,
        ),  # hash set by the trigger
    )
    return aid


def verify_chain(conn: Conn) -> int | None:
    """Recompute every hash; returns the seq of the first broken row, or None when the chain is intact."""
    prev = "genesis"
    for r in conn.execute(
        """select seq, audit_id, account_id, actor, action, object_type, object_id, detail::text d, prev_hash, hash,
                  to_char(at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US') ts from trading.audit_events order by seq"""
    ).fetchall():
        body = "|".join([prev, r["audit_id"], r["account_id"] or "", r["actor"], r["action"], r["object_type"],
                         r["object_id"], r["d"], r["ts"]])  # fmt: skip
        h = hashlib.sha256(body.encode()).hexdigest()
        if r["prev_hash"] != prev or r["hash"] != h:
            return int(r["seq"])
        prev = h
    return None
