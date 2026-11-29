"""DP 2.20 court dockets and milestone candidates (AC-47; OQ-67). SYNTHETIC CourtListener-format fixture (虚构 case)."""

import json
from datetime import UTC, datetime, timedelta
from urllib.error import URLError

import psycopg
import pytest

from sr.events.dockets import Case, classify, pending_candidates, poll_case, review
from sr.events.identity import case_key
from sr.events.merge import EvidenceIn, attach_evidence
from sr.evidence.sources.courtlistener import CourtListenerSource
from sr.evidence.sources.transport import ArchiveTransport
from tests.conftest import EVIDENCE_ARCHIVE
from tests.test_page_runs import as_user

T = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
CASE = Case("D.Del.", "1:26-cv-99001", "99000001")


class Flaky:
    """Archive transport that can go down, and can append entries (a later poll sees new filings)."""

    def __init__(self) -> None:
        self.inner = ArchiveTransport(EVIDENCE_ARCHIVE)
        self.down = False
        self.extra: list[dict] = []  # type: ignore[type-arg]

    def get(self, url: str) -> bytes:
        if self.down:
            raise URLError("connection refused (synthetic)")
        body = json.loads(self.inner.get(url))
        body["results"] += self.extra
        return json.dumps(body).encode()

    def meta(self, url: str) -> dict:  # type: ignore[type-arg]
        return {}


def test_classify_entry_types() -> None:
    assert classify("ORDER granting 12 Motion to Stay") == "order"
    assert classify("MOTION for Order to Show Cause") == "motion"  # starts with MOTION
    assert classify("MEMORANDUM OPINION and Order") == "opinion"
    assert classify("Jury Verdict for plaintiff") == "verdict"
    assert classify("FINAL JUDGMENT") == "judgment"
    assert classify("NOTICE OF APPEAL to the Federal Circuit") == "appeal_notice"
    assert classify("Joint Stipulation of Dismissal") == "settlement"
    assert classify("Letter to the court") == "other"


def test_ac47_poll_dedupes_and_proposes_candidates(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    tr = Flaky()
    src = CourtListenerSource(tr)
    r = poll_case(conn, src, CASE, T, storage=doc_storage)
    assert r.status == "ok" and len(r.new_entries) == 4  # the unnumbered remark is skipped
    types = {
        x["entry_no"]: x["t"]
        for x in conn.execute("select entry_no, entry_type::text as t from docket_entries")
    }
    assert types == {1: "complaint", 12: "motion", 15: "order", 16: "opinion"}
    assert len(r.candidates) == 1  # only the order proposes a milestone
    assert (
        conn.execute("select count(*) as n from event_milestones").fetchone()["n"] == 0
    )  # nothing written yet
    again = poll_case(conn, src, CASE, T + timedelta(minutes=30), storage=doc_storage)
    assert again.status == "ok" and again.new_entries == [] and again.candidates == []  # deduplicated
    tr.extra = [
        {"id": 9, "entry_number": 31, "date_filed": "2026-12-04", "description": "JURY VERDICT (synthetic)"}
    ]
    third = poll_case(conn, src, CASE, T + timedelta(days=2), storage=doc_storage)
    assert len(third.new_entries) == 1 and len(third.candidates) == 1
    c = conn.execute(
        "select milestone_type::text as m, status::text as s from milestone_candidates where candidate_id = %s",
        (third.candidates[0],),
    ).fetchone()
    assert (c["m"], c["s"]) == ("verdict", "pending_review")
    filed = conn.execute("select filed_at, available_at from docket_entries where entry_no = 31").fetchone()
    assert filed["filed_at"] == datetime(2026, 12, 4, 5, tzinfo=UTC) and filed[
        "available_at"
    ] >= T + timedelta(days=2)


def test_ac47_candidate_needs_review_before_milestone(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    src = CourtListenerSource(Flaky())
    r = poll_case(conn, src, CASE, T, storage=doc_storage)
    cid = r.candidates[0]
    complaint = conn.execute("select doc_version_id from docket_entries where entry_no = 1").fetchone()[
        "doc_version_id"
    ]
    ev = attach_evidence(
        conn,
        case_key(CASE.court, CASE.case_number),
        "litigation_regulatory",
        EvidenceIn(complaint, "complaint filed (synthetic)", {}, "primary_confirmed", "docket-1"),
    ).event_id
    assert [p["candidate_id"] for p in pending_candidates(conn)] == [cid]
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_user(conn, "r1", "researcher"):
        review(conn, cid, "accepted", ev)  # a researcher cannot accept
    with pytest.raises(psycopg.errors.InvalidParameterValue), as_user(conn, "rv1", "reviewer"):
        review(conn, cid, "accepted")  # no event to attach it to
    with as_user(conn, "rv1", "reviewer"):
        mid = review(conn, cid, "accepted", ev, "stay order confirmed against the docket (synthetic)")
    m = conn.execute("select * from event_milestones where milestone_id = %s", (mid,)).fetchone()
    assert m["milestone_type"] == "order" and m["status"] == "occurred" and m["decision_body"] == "D.Del."
    evd = conn.execute(
        "select ds.kind::text as kind from event_evidence e join source_document_versions v using (doc_version_id) "
        "join source_documents d on d.doc_id = v.doc_id join data_sources ds on ds.source_id = d.source_id "
        "where e.evidence_id = any(%s)",
        (m["evidence_ids"],),
    ).fetchall()
    assert [x["kind"] for x in evd] == ["court"]  # cited as court evidence (court_order confirm source)
    c = conn.execute(
        "select status::text as s, reviewed_by from milestone_candidates where candidate_id = %s", (cid,)
    ).fetchone()
    assert (c["s"], c["reviewed_by"]) == ("accepted", "rv1")
    with pytest.raises(psycopg.errors.InvalidParameterValue), as_user(conn, "rv1", "reviewer"):
        review(conn, cid, "rejected", note="again")  # decided once


def test_rejection_needs_a_note(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    cid = poll_case(conn, CourtListenerSource(Flaky()), CASE, T, storage=doc_storage).candidates[0]
    with pytest.raises(psycopg.errors.InvalidParameterValue), as_user(conn, "rv1", "reviewer"):
        review(conn, cid, "rejected")
    with as_user(conn, "rv1", "reviewer"):
        assert review(conn, cid, "rejected", note="procedural order, not a milestone (synthetic)") is None
    assert conn.execute("select count(*) as n from event_milestones").fetchone()["n"] == 0


def test_ac47_unreachable_source_is_source_down_not_quiet(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    tr = Flaky()
    tr.down = True
    r = poll_case(conn, CourtListenerSource(tr), CASE, T, storage=doc_storage)
    assert r.status == "source_down" and r.new_entries == [] and "URLError" in r.detail
    h = conn.execute(
        "select status::text as s from data_source_health where source_id = 'src_courtlistener'"
    ).fetchone()
    a = conn.execute(
        "select kind::text as k from alerts where ref = 'src_courtlistener' and resolved_at is null"
    ).fetchall()
    assert h["s"] == "down" and [x["k"] for x in a] == ["source_down"]
    tr.down = False
    assert (
        poll_case(conn, CourtListenerSource(tr), CASE, T + timedelta(minutes=30), storage=doc_storage).status
        == "ok"
    )
    assert (
        conn.execute(
            "select count(*) as n from alerts where ref = 'src_courtlistener' and resolved_at is null"
        ).fetchone()["n"]
        == 0
    )


def test_live_needs_token(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("COURTLISTENER_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="COURTLISTENER_API_TOKEN"):
        CourtListenerSource(Flaky(), archive=False).url("1")
