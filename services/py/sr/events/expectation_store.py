"""Expectation snapshots and their revision chain (DP 2.21; AC-48; DC expectation_snapshots; OQ-67).

A new snapshot for the same company, metric, fiscal period, expectation type and accounting basis points at
the previous one (`revision_of_exp_id`), so the chain is one line ordered by snapshot_as_of. Rows are
append-only. `as_of()` returns the version that was available at a point in time; `revision()` is the
"expectation revision" feature (latest vs previous, both as known then).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sr.db import Conn
from sr.ids import new_id
from sr.timeguard import LookaheadError, ensure_utc

KEY = ("company_id", "metric", "fiscal_period", "expectation_type", "accounting_basis")
COLS = (
    "exp_id",
    "company_id",
    "metric",
    "fiscal_period",
    "value",
    "range_low",
    "range_high",
    "unit",
    "accounting_basis",
    "expectation_type",
    "snapshot_as_of",
    "snapshot_precision",
    "available_at",
    "source_id",
    "revision_of_exp_id",
)


def _t(x: datetime, name: str) -> datetime:
    return ensure_utc(x, name).to_pydatetime()


def record(conn: Conn, snap: dict[str, Any]) -> str:
    """Insert one snapshot, linking it to the current head of its chain. Returns exp_id."""
    s: dict[str, Any] = {c: snap.get(c) for c in COLS}
    s["exp_id"] = s["exp_id"] or new_id("exp")
    s["snapshot_as_of"] = _t(s["snapshot_as_of"], "snapshot_as_of")
    s["available_at"] = _t(s["available_at"], "available_at")
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", ("|".join(str(s[k]) for k in KEY),))
        head = conn.execute(
            """select e.exp_id, e.snapshot_as_of from expectation_snapshots e
                where e.company_id = %s and e.metric = %s and e.fiscal_period = %s and e.expectation_type = %s
                  and e.accounting_basis = %s
                  and not exists (select 1 from expectation_snapshots n where n.revision_of_exp_id = e.exp_id)""",
            tuple(s[k] for k in KEY),
        ).fetchone()
        if head is not None and head["snapshot_as_of"] >= s["snapshot_as_of"]:
            raise ValueError(
                f"{s['metric']} {s['fiscal_period']}: snapshot {s['snapshot_as_of'].isoformat()} is not newer than the "
                f"chain head {head['exp_id']} ({head['snapshot_as_of'].isoformat()})"
            )
        s["revision_of_exp_id"] = head["exp_id"] if head else None
        conn.execute(
            f"insert into expectation_snapshots ({', '.join(COLS)}) values ({', '.join(['%s'] * len(COLS))})",
            [s[c] for c in COLS],
        )
    return str(s["exp_id"])


def chain(conn: Conn, exp_id: str) -> list[dict[str, Any]]:
    """The chain ending at exp_id, oldest first."""
    rows = conn.execute(
        """with recursive c as (select * from expectation_snapshots where exp_id = %s
             union all select e.* from expectation_snapshots e join c on e.exp_id = c.revision_of_exp_id)
           select * from c order by snapshot_as_of""",
        (exp_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def as_of(
    conn: Conn,
    company_id: str,
    metric: str,
    fiscal_period: str,
    at: datetime,
    expectation_type: str = "analyst_consensus",
    accounting_basis: str | None = None,
) -> dict[str, Any] | None:
    """The newest snapshot available at `at` (later revisions are invisible)."""
    r = conn.execute(
        """select * from expectation_snapshots where company_id = %s and metric = %s and fiscal_period = %s
             and expectation_type = %s and (%s::text is null or accounting_basis::text = %s) and available_at <= %s
           order by snapshot_as_of desc limit 1""",
        (
            company_id,
            metric,
            fiscal_period,
            expectation_type,
            accounting_basis,
            accounting_basis,
            _t(at, "at"),
        ),
    ).fetchone()
    return dict(r) if r else None


def read(conn: Conn, exp_id: str, at: datetime) -> dict[str, Any]:
    r = conn.execute("select * from expectation_snapshots where exp_id = %s", (exp_id,)).fetchone()
    if r is None:
        raise KeyError(exp_id)
    if r["available_at"] > _t(at, "at"):
        raise LookaheadError(
            f"{exp_id} available_at {r['available_at'].isoformat()} is after {_t(at, 'at').isoformat()}"
        )
    return dict(r)


def _mid(r: dict[str, Any]) -> float | None:
    if r["value"] is not None:
        return float(r["value"])
    if r["range_low"] is not None and r["range_high"] is not None:
        return (float(r["range_low"]) + float(r["range_high"])) / 2
    return None


def revision(
    conn: Conn,
    company_id: str,
    metric: str,
    fiscal_period: str,
    at: datetime,
    expectation_type: str = "analyst_consensus",
    accounting_basis: str | None = None,
) -> dict[str, Any] | None:
    """Latest vs its predecessor as known at `at` (range guidance uses the midpoint)."""
    cur = as_of(conn, company_id, metric, fiscal_period, at, expectation_type, accounting_basis)
    if cur is None or cur["revision_of_exp_id"] is None:
        return None
    prev = read(conn, cur["revision_of_exp_id"], at)  # an earlier link is always available earlier
    a, b = _mid(prev), _mid(cur)
    if a is None or b is None:
        return None
    return {
        "exp_id": cur["exp_id"],
        "previous_exp_id": prev["exp_id"],
        "change": b - a,
        "change_pct": (b / a - 1) * 100 if a else None,
    }


def snapshots_for(conn: Conn, company_id: str, at: datetime) -> list[dict[str, Any]]:
    """All snapshots available at `at`, in the shape sr.events.expectations.compare() takes."""
    rows = conn.execute(
        "select * from expectation_snapshots where company_id = %s and available_at <= %s order by snapshot_as_of",
        (company_id, _t(at, "at")),
    ).fetchall()
    out = []
    for r in rows:
        d = {k: v for k, v in dict(r).items() if v is not None or k == "revision_of_exp_id"}
        for k in ("value", "range_low", "range_high"):
            if d.get(k) is not None:
                d[k] = float(d[k])
        out.append(d)
    return out
