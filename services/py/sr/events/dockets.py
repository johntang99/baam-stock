"""Court docket polling and milestone candidates (DP 2.20; AC-47; DC docket_entries, milestone_candidates; OQ-67).

poll_case(): new entries are stored once (unique court + case + entry number) together with a source document
(so an accepted milestone can cite it as court evidence); `order` / `judgment` / `verdict` entries propose a
milestone candidate. Nothing is written to event_milestones until a reviewer accepts the candidate
(`review_milestone_candidate`, migration 0010). An unreachable source records `down` health and a
`source_down` alert and returns status `source_down` — never "no new entries".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any, Literal

from sr.calendar.calendar import et_to_utc
from sr.config import load
from sr.db import Conn
from sr.events.identity import case_key
from sr.evidence.ingest import ingest
from sr.evidence.sources.base import RawDocument
from sr.evidence.sources.courtlistener import CourtListenerSource, RawDocketEntry
from sr.evidence.storage import LocalDocStorage
from sr.ids import new_id
from sr.ops.alerts import open_alert, resolve_alerts
from sr.ops.notify import Notifier
from sr.timeguard import ensure_utc


@dataclass(frozen=True)
class Case:
    court: str
    case_number: str
    docket_id: str


@dataclass
class PollResult:
    status: Literal["ok", "source_down"]
    new_entries: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    detail: str = ""


def classify(text: str) -> str:
    t = text.strip().lower()
    for r in load("dockets")["entry_type_rules"]:
        if re.search(r["pattern"], t):
            return str(r["type"])
    return "other"


def entry_id(case: Case, n: int) -> str:
    return f"dkt_{case.court.lower()}_{re.sub(r'[^0-9a-z]+', '-', case.case_number.lower())}_{n}"


def _health(conn: Conn, source_id: str, now: datetime, status: str, note: str) -> None:
    src = conn.execute(
        "select license_scope, verification_status from data_sources where source_id = %s", (source_id,)
    ).fetchone()
    last = conn.execute(
        """select max(checked_at) as t from data_source_health where source_id = %s and status <> 'down'""",
        (source_id,),
    ).fetchone()
    conn.execute(
        """insert into data_source_health (source_id, checked_at, status, last_success_at, license_scope,
             verification_status, note)
           values (%s, %s, %s::health_status, %s, %s, %s, %s) on conflict (source_id, checked_at) do nothing""",
        (
            source_id,
            now,
            status,
            now if status == "healthy" else (last["t"] if last else None),
            src["license_scope"] if src else "public",
            src["verification_status"] if src else "proposed",
            note[:500],
        ),
    )


def _store(
    conn: Conn,
    src: CourtListenerSource,
    case: Case,
    e: RawDocketEntry,
    now: datetime,
    event_id: str | None,
    storage: LocalDocStorage | None,
) -> tuple[str, str | None] | None:
    did = entry_id(case, e.entry_no)
    if conn.execute("select 1 from docket_entries where docket_entry_id = %s", (did,)).fetchone():
        return None
    filed = et_to_utc(e.date_filed, time(0, 0))  # day precision: ET midnight of the filing date
    doc = ingest(
        conn,
        RawDocument(
            source_id=src.source_id,
            external_ref=f"{case.court}|{case.case_number}|{e.entry_no}",
            title=e.description[:300] or f"docket entry {e.entry_no}",
            content=json.dumps(e.body, sort_keys=True, ensure_ascii=False).encode(),
            content_type="application/json",
            received_at=now,
            locator=f"docket:{case.court}:{case.case_number}#{e.entry_no}",
            source_published_at=filed,
            source_published_precision="day",
        ),
        now=now,
        storage=storage,
    )
    etype = classify(e.description)
    dv = conn.execute(
        "select available_at from source_document_versions where doc_version_id = %s", (doc.doc_version_id,)
    ).fetchone()
    conn.execute(
        """insert into docket_entries (docket_entry_id, event_id, court, case_number, entry_no, entry_type, filed_at,
             entered_at, title, doc_version_id, source_id, available_at)
           values (%s,%s,%s,%s,%s,%s::docket_entry_type,%s,%s,%s,%s,%s,%s)""",
        (
            did,
            event_id,
            case.court,
            case.case_number,
            e.entry_no,
            etype,
            filed,
            e.entered_at,
            e.description[:1000] or f"docket entry {e.entry_no}",
            doc.doc_version_id,
            src.source_id,
            dv["available_at"] if dv else now,
        ),
    )
    mt = load("dockets")["candidate_milestone_by_entry_type"].get(etype)
    if mt is None:
        return did, None
    cid = new_id("mcand")
    conn.execute(
        """insert into milestone_candidates (candidate_id, docket_entry_id, event_id, milestone_type, proposed_at, status,
             reason, created_at)
           values (%s,%s,%s,%s,%s,'pending_review',%s,%s) on conflict (docket_entry_id, milestone_type) do nothing""",
        (
            cid,
            did,
            event_id,
            mt,
            filed,
            f"Docket entry {e.entry_no} is {etype} ({case.court} {case.case_number}); awaiting manual confirmation",
            now,
        ),
    )
    return did, cid


def poll_case(
    conn: Conn,
    src: CourtListenerSource,
    case: Case,
    now: datetime,
    notifier: Notifier | None = None,
    storage: LocalDocStorage | None = None,
) -> PollResult:
    t = ensure_utc(now, "now").to_pydatetime()
    try:
        entries = src.entries(case.docket_id)
    except (OSError, ValueError) as err:  # unreachable / not archived / malformed body
        msg = f"{case.court} {case.case_number}: {type(err).__name__}: {err}"
        _health(conn, src.source_id, t, "down", msg)
        open_alert(
            conn,
            "source_down",
            src.source_id,
            "warning",
            f"Court docket source unreachable: {msg}",
            t,
            notifier,
        )
        return PollResult("source_down", detail=msg)
    _health(conn, src.source_id, t, "healthy", f"{case.court} {case.case_number}: {len(entries)} entries")
    resolve_alerts(conn, "source_down", src.source_id, t)
    ev = conn.execute(
        "select event_id from events where identity_key = %s", (case_key(case.court, case.case_number),)
    ).fetchone()
    out = PollResult("ok")
    with conn.transaction():
        for e in entries:
            r = _store(conn, src, case, e, t, ev["event_id"] if ev else None, storage)
            if r is None:
                continue
            out.new_entries.append(r[0])
            if r[1]:
                out.candidates.append(r[1])
    return out


def pending_candidates(conn: Conn) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            """select c.*, d.court, d.case_number, d.entry_no, d.title from milestone_candidates c
                 join docket_entries d using (docket_entry_id) where c.status = 'pending_review' order by c.proposed_at"""
        )
    ]


def review(
    conn: Conn, candidate_id: str, decision: str, event_id: str | None = None, note: str | None = None
) -> str | None:
    """Calls the checked SQL function; the session must carry a reviewer's JWT claims (pages / operator tools)."""
    r = conn.execute(
        "select review_milestone_candidate(%s, %s, %s, %s) as m", (candidate_id, decision, event_id, note)
    ).fetchone()
    return r["m"] if r else None
