"""DP 3.13 compliance checks and audit (restricted content, display licences; MP 附录 B; DC §10; OQ-74).
SYNTHETIC data (虚构)."""

from datetime import timedelta

import psycopg
import pytest
from psycopg.types.json import Jsonb

from sr.events.merge import EvidenceIn, Link, attach_evidence
from sr.features.event_feats import event_times
from sr.ids import new_id
from sr.ops.compliance import run_checks
from sr.pipeline.orchestrator import run_pipeline
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_events_db import T, doc
from tests.test_forecast import NVDA, SLOT
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=13))


def evidence(conn, storage, ref: str, source: str, visibility: str, key: str) -> tuple[str, str, str]:  # type: ignore[no-untyped-def]
    dv = doc(conn, storage, ref, f"synthetic text {ref}".encode(), source)
    conn.execute("update source_document_versions set visibility = %s::visibility where doc_version_id = %s",
                 (visibility, dv))  # fmt: skip
    m = attach_evidence(conn, key, "policy_export", EvidenceIn(dv, f"claim {ref}", {"char_start": 0, "char_end": 5},
                                                               "media_report", f"origin:{ref}"),
                        [Link(NVDA, "regulated_party")], now=T)  # fmt: skip
    return dv, m.evidence_id, m.event_id


def test_compliance_findings_alert_and_clean_rerun(conn, provider, doc_storage, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _, e_pub, _ = evidence(conn, doc_storage, "fr-ok", "src_federal_register", "public", "policy:BIS:ok-1")
    dv_int, e_int, _ = evidence(
        conn, doc_storage, "sub-1", "src_user_submission", "public", "policy:BIS:sub-1"
    )
    dv_r, e_r, ev_r = evidence(
        conn, doc_storage, "leak-1", "src_company_ir", "restricted_review", "policy:BIS:leak-1"
    )
    conn.execute(
        """insert into event_analysis_versions (analysis_id, event_id, security_id, analysis_version, analysis_kind,
               analysis_as_of, evidence_ids, market_explanation, prediction_readiness)
           values ('eav_cpl1', %s, %s, 1, 'flash', %s, %s, %s, '{}')""",
        (ev_r, NVDA, T + timedelta(minutes=1), [e_pub],
         Jsonb({"status": "partial", "observed_facts": [], "counter_evidence": [],
                "possible_drivers": [{"text": "SYNTHETIC driver", "evidence_ids": [e_r], "quote_ids": []}]})),
    )  # fmt: skip
    res = run_pipeline(conn, [NVDA], ["regular_60m"], "replay", SLOT, ctx(conn, provider, tmp_path))
    run = dict(conn.execute("select r.* from prediction_runs r join predictions p using (run_id) where p.prediction_id = %s",
                            (res.outputs["prediction_ids"][0],)).fetchone())  # fmt: skip
    run |= {
        "run_id": new_id("run"),
        "idempotency_key": run["idempotency_key"] + "|cpl",
        "event_analysis_ids": ["eav_cpl1"],
    }
    js = {"evidence_gaps"}
    conn.execute(f"insert into prediction_runs ({', '.join(run)}) values ({', '.join(['%s'] * len(run))})",
                 [Jsonb(v) if k in js and isinstance(v, dict) else v for k, v in run.items()])  # fmt: skip
    sid = "sub_cpl1"
    conn.execute(
        """insert into user_submissions (submission_id, submitted_by, security_ids, input_kind, text, submitted_at, status,
               visibility) values (%s, 'u1', %s, 'text', 'SYNTHETIC', %s, 'rejected_restricted', 'shared')""",
        (sid, [NVDA], T),
    )
    # features and the pipeline's own analyses never use evidence held for review
    assert ev_r not in set(event_times(conn, [NVDA], SLOT)["event_id"])
    cites = conn.execute(
        "select analysis_id from event_analysis_versions where %s = any(evidence_ids)", (e_r,)
    ).fetchall()
    assert cites == []
    at = SLOT + timedelta(days=1)
    r = run_checks(conn, at)
    assert r.status == "findings"
    by = {}
    for f in r.findings:
        by.setdefault(f["check"], set()).add(f["object_id"])
    assert by["restricted_cited_in_viewer_content"] == {"eav_cpl1"}
    assert by["public_evidence_not_display_licensed"] == {dv_int, e_int}
    assert by["restricted_in_features"] == {run["run_id"]}
    assert by["restricted_submission_visible"] == {sid}
    cited = next(f for f in r.findings if f["check"] == "restricted_cited_in_viewer_content")
    assert cited["detail"] == {"evidence_id": e_r, "visibility": "restricted_review", "field": "market_explanation",
                               "security_id": NVDA} and cited["severity"] == "critical"  # fmt: skip
    a = conn.execute("select * from alerts where alert_id = %s", (r.alert_id,)).fetchone()
    assert a["kind"] == "compliance" and a["severity"] == "critical" and a["resolved_at"] is None
    assert {c["check"]: c["n_findings"] for c in r.checks}["public_evidence_not_display_licensed"] == 2
    # a person resolves each finding (re-classify, release after review, un-share); the rerun is clean
    # re-classifying the unlicensed evidence as internal makes the viewer-readable analysis citing it a warning
    conn.execute(
        "update source_document_versions set visibility = 'internal' where doc_version_id = %s", (dv_int,)
    )
    conn.execute("update event_evidence set visibility = 'internal' where evidence_id = %s", (e_int,))
    mid = run_checks(conn, at + timedelta(minutes=30))
    internal = [f for f in mid.findings if f["check"] == "restricted_cited_in_viewer_content"
                and f["detail"]["evidence_id"] == e_int]  # fmt: skip
    assert internal and all(f["severity"] == "warning" for f in internal)
    # ... so the licence is obtained instead (SYNTHETIC) and the evidence shown again
    conn.execute(
        "update data_sources set license_scope = 'licensed_display' where source_id = 'src_user_submission'"
    )
    conn.execute(
        "update source_document_versions set visibility = 'public' where doc_version_id = %s", (dv_int,)
    )
    conn.execute("update event_evidence set visibility = 'public' where evidence_id = %s", (e_int,))
    conn.execute(
        "update source_document_versions set visibility = 'public' where doc_version_id = %s", (dv_r,)
    )
    conn.execute("update event_evidence set visibility = 'public' where evidence_id = %s", (e_r,))
    conn.execute(
        "update user_submissions set visibility = 'submitter_and_reviewers' where submission_id = %s", (sid,)
    )
    r2 = run_checks(conn, at + timedelta(hours=1))
    assert r2.status == "pass" and r2.findings == [] and r2.alert_id is None
    assert conn.execute("select resolved_at from alerts where alert_id = %s", (r.alert_id,)).fetchone()[
        "resolved_at"
    ]
    rows = conn.execute("select status from compliance_runs order by created_at").fetchall()
    assert [x["status"] for x in rows] == ["findings", "findings", "pass"]
    log = conn.execute(
        "select actor, detail from audit_log where action = 'compliance_run' order by at"
    ).fetchall()
    assert [x["detail"]["status"] for x in log] == ["findings", "findings", "pass"] and log[0][
        "actor"
    ] == "system:compliance"
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update compliance_runs set status = 'pass'")
    with as_user(conn, "v1", "viewer", "selected_v3"):  # back office only
        assert conn.execute("select count(*) n from compliance_runs").fetchone()["n"] == 0
        assert conn.execute("select count(*) n from audit_trail").fetchone()["n"] == 0
    with as_user(conn, "r1", "researcher"):
        assert (
            conn.execute("select count(*) n from audit_trail where source = 'audit_log'").fetchone()["n"] == 3
        )
