"""DP 2.27-2.28 user submissions and supplement runs (D-47, D-48; MP §7.2; AC-59, AC-60, AC-61; OQ-71).

Page calls run as the `authenticated` role (as_user), the same way the web app reaches the functions of migration
0012. Pages and documents are SYNTHETIC (虚构). The database clock is real time while the synthetic market day is
2026-12-01, so after a request the tests move `submitted_at` / `as_of` onto the synthetic clock (plumbing only).
"""

import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sr.events.merge import EvidenceIn, Link, attach_evidence
from sr.evidence.collection_log import run_collection
from sr.evidence.sources.base import RawDocument
from sr.pipeline import orchestrator as orch
from sr.pipeline.orchestrator import run_pipeline
from sr.submissions.fetch import ArchiveLinkFetcher, FetchError, check_public_url
from sr.submissions.verify import final_categories, suggest_categories, user_items, verify_submission
from sr.timeguard import LookaheadError
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import NVDA, SLOT
from tests.test_page_runs import as_user, open_level
from tests.test_pipeline import ctx

TARGETS = ["regular_60m", "regular_60m_move"]
SUB_AT = SLOT + timedelta(minutes=1)
MEDIA = "https://www.reuters.com/technology/synthetic-nvda-orders"  # SYNTHETIC page
ORIGIN = "https://www.sec.gov/Archives/edgar/data/1045810/synthetic-8k.htm"
DEMAND = (
    "<html><title>Hyperscaler orders lift NVIDIA (synthetic)</title><body>A hyperscaler customer placed new orders; "
    "bookings and demand rose while foundry capacity, wafer supply and supply shortages remain tight. "
    f'See the filing <a href="{ORIGIN}">8-K</a>. Revenue guidance 12.5% higher; datacenter shipments.</body></html>'
)
FILING = (
    "<html><title>Form 8-K (synthetic)</title><body>NVIDIA Corporation current report. Revenue guidance 12.5% higher "
    "for datacenter shipments; hyperscaler customer agreement.</body></html>"
)


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=21))


def pages() -> ArchiveLinkFetcher:
    return ArchiveLinkFetcher(
        {
            MEDIA: (200, "text/html", DEMAND, None),
            ORIGIN: (200, "text/html", FILING, SLOT - timedelta(hours=2)),
            "https://www.reuters.com/plain": (
                200,
                "text/html",
                "<title>Chip note</title>NVIDIA demand note.",
                None,
            ),
            "https://blog.example.org/leak": (
                200,
                "text/html",
                "<title>Draft</title>NOT FOR PUBLIC RELEASE: NVIDIA draft outlook revenue.",
                None,
            ),
        }
    )


def submit(conn, user: str, role: str = "viewer", **kw):  # type: ignore[no-untyped-def]
    args = {
        "p_input_kind": "link",
        "p_url": None,
        "p_text": None,
        "p_user_categories": [],
        "p_user_note": None,
    } | kw
    with as_user(conn, user, role):
        r = conn.execute(
            """select * from submit_user_submission(%s, %s, %s, %s, %s, %s)""",
            (
                NVDA,
                args["p_input_kind"],
                args["p_url"],
                args["p_text"],
                args["p_user_categories"],
                args["p_user_note"],
            ),
        ).fetchone()
    conn.execute(
        "update user_submissions set submitted_at = %s where submission_id = %s", (SUB_AT, r["submission_id"])
    )
    return r["submission_id"], r["created"]


def sub(conn, sid: str):  # type: ignore[no-untyped-def]
    return conn.execute("select * from user_submissions where submission_id = %s", (sid,)).fetchone()


# ---------------------------------------------------------------- categories (no DB)
def test_category_suggestion_is_multi_label() -> None:
    s = suggest_categories("Hyperscaler customer orders rise; foundry capacity and wafer supply stay tight.")
    conf = {x["category"]: x["confidence"] for x in s}
    assert conf["supply_chain"] >= 0.6 and conf["customer_demand"] >= 0.6
    assert final_categories(["customer_demand"], s)[:2] == ["customer_demand", "supply_chain"]
    assert final_categories([], []) == ["other"]


def test_untrusted_urls_are_refused_before_fetching() -> None:
    for bad in ["file:///etc/passwd", "http://127.0.0.1/x", "http://localhost/x", "http://10.0.0.8/x",
                "http://user:pw@example.org/", "http://example.org:8080/", "http://[::1]/"]:  # fmt: skip
        with pytest.raises(FetchError):
            check_public_url(bad, resolve=False)
    check_public_url("https://www.sec.gov/x", resolve=False)


# ---------------------------------------------------------------- AC-59
def test_ac59_submit_classify_duplicate_and_idempotent(conn) -> None:  # type: ignore[no-untyped-def]
    sid, made = submit(conn, "u1", p_url=MEDIA, p_user_categories=["customer_demand"])
    assert made and sub(conn, sid)["status"] == "received"
    job = conn.execute(
        "select job_type, payload from jobs where idempotency_key = %s", (f"verify_submission|{sid}",)
    ).fetchone()
    assert job["job_type"] == "ingest_doc" and job["payload"] == {"submission_id": sid}
    v = verify_submission(conn, sid, pages(), SUB_AT + timedelta(seconds=5))
    s = sub(conn, sid)
    sys = {x["category"]: x["confidence"] for x in s["system_categories"]}
    assert sys["supply_chain"] >= 0.6 and "supply_chain" in s["final_categories"]
    assert s["final_categories"][0] == "customer_demand"
    item = conn.execute("select * from collection_items where item_id = %s", (v.item_id,)).fetchone()
    assert (
        item["channel"] == "user_submission" and item["submission_id"] == sid and item["submitted_by"] == "u1"
    )
    assert item["received_at"] == item["available_at"] == SUB_AT  # never back-dated (D-47)
    # same user, same URL -> the original submission
    again, made2 = submit(conn, "u1", p_url=MEDIA)
    assert again == sid and not made2
    # text without a link -> unverified (pending review)
    tid, _ = submit(conn, "u1", p_input_kind="text", p_text="Heard NVIDIA demand is strong this week.")
    t = verify_submission(conn, tid, pages(), SUB_AT)
    assert t.status == "unverified"
    assert (
        conn.execute("select disposition from collection_items where item_id = %s", (t.item_id,)).fetchone()[
            "disposition"
        ]
        == "pending_review"
    )
    # another user's identical content -> duplicate of the item already in the system
    did, _ = submit(conn, "u2", p_input_kind="text", p_text="Heard NVIDIA demand is strong this week.")
    d = verify_submission(conn, did, pages(), SUB_AT)
    assert d.status == "duplicate" and sub(conn, did)["verification"]["duplicate_of_item_id"] == t.item_id
    # the submission's collection run never becomes the security's latest run or its watermark
    from sr.snapshot.builder import evidence_watermark

    wm, issues, run = evidence_watermark(conn, NVDA, SUB_AT + timedelta(minutes=1), SLOT.date())
    assert run is None and {"issue": "no_collection_run"} in issues


def test_submit_validation_and_visibility(conn) -> None:  # type: ignore[no-untyped-def]
    for kw in [
        {"p_input_kind": "file"},
        {"p_input_kind": "link", "p_url": "ftp://x"},
        {"p_input_kind": "text", "p_text": "   "},
        {"p_input_kind": "link", "p_url": MEDIA, "p_user_categories": ["bogus"]},
    ]:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            submit(conn, "u1", **kw)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        submit(conn, "u1", role=None, p_url=MEDIA)  # no role
    sid, _ = submit(conn, "u1", p_url=MEDIA)
    with as_user(conn, "u2", "viewer"):
        assert conn.execute("select count(*) n from user_submissions").fetchone()["n"] == 0
    with as_user(conn, "u1", "viewer"):
        assert [r["submission_id"] for r in conn.execute("select submission_id from user_submissions")] == [
            sid
        ]
    with as_user(conn, "r1", "researcher"):
        assert conn.execute("select count(*) n from user_submissions").fetchone()["n"] == 1


# ---------------------------------------------------------------- AC-60
def test_ac60_verification_outcomes(conn) -> None:  # type: ignore[no-untyped-def]
    # an earlier system collection run for NVDA ending after the original's publication: we missed it
    run_collection(conn, NVDA, [], SLOT - timedelta(hours=1), SLOT, now=SLOT)
    sid, _ = submit(conn, "u1", p_url=MEDIA)
    v = verify_submission(conn, sid, pages(), SUB_AT)
    s = sub(conn, sid)
    assert v.status == "verified_primary" and s["missed_by_system"] is True
    assert (
        s["verification"]["origin_url"] == ORIGIN and s["verification"]["origin_source_id"] == "src_sec_edgar"
    )
    assert {c["check"]: c["result"] for c in s["verification"]["checks"]} | {} == {
        "link_reachable": "pass",
        "mnpi_screen": "pass",
        "duplicate_check": "pass",
        "domain_reputation": "pass",
        "origin_traced": "pass",
        "content_matches_origin": "pass",
        "timestamp_consistent": "pass",
    }
    assert s["visibility"] == "shared"  # verified -> shared (D-48 rule 6)
    m, _ = submit(conn, "u1", p_url="https://www.reuters.com/plain")
    assert verify_submission(conn, m, pages(), SUB_AT).status == "media_level"
    gone, _ = submit(conn, "u1", p_url="https://www.reuters.com/gone-404")
    g = verify_submission(conn, gone, pages(), SUB_AT)
    assert g.status == "fetch_failed" and sub(conn, gone)["verification"]["http_status"] == 404
    leak, _ = submit(conn, "u1", p_url="https://blog.example.org/leak")
    lk = verify_submission(conn, leak, pages(), SUB_AT)
    item = conn.execute(
        "select title, snippet, disposition from collection_items where item_id = %s", (lk.item_id,)
    ).fetchone()
    assert lk.status == "rejected_restricted" and item["disposition"] == "excluded_restricted"
    assert "Restricted" in item["title"] and item["snippet"] is None
    priv, _ = submit(conn, "u1", p_url="http://127.0.0.1/admin")
    assert verify_submission(conn, priv, pages(), SUB_AT).status == "fetch_failed"
    # replay: a user item is invisible before its submission time
    with pytest.raises(LookaheadError):
        user_items(conn, [sid], SUB_AT - timedelta(seconds=1))
    assert [u.item_id for u in user_items(conn, [sid], SUB_AT)] == [v.item_id]


# ---------------------------------------------------------------- AC-61
class RecordingSource:
    source_id = "src_federal_register"

    def __init__(self) -> None:
        self.polls: list[datetime] = []

    def poll(self, since_utc: datetime) -> list[RawDocument]:
        self.polls.append(since_utc)
        return []


def _event_with_evidence(conn) -> str:  # type: ignore[no-untyped-def]
    """A SYNTHETIC export-policy event for NVDA with primary evidence available before the 10:00 slot."""
    conn.execute(
        """insert into source_documents (doc_id, source_id, canonical_url, external_ref, subject_company_ids)
           values ('doc_sub_demo', 'src_federal_register', 'https://www.federalregister.gov/d/demo', 'demo', '{co_nvda}')"""
    )
    conn.execute(
        """insert into source_document_versions (doc_version_id, doc_id, version, content_hash, received_at, available_at,
             source_published_at, source_published_precision, arrival_mode, visibility)
           values ('dv_sub_demo', 'doc_sub_demo', 1, repeat('a', 64), %s, %s, %s, 's', 'archived', 'public')""",
        (SLOT - timedelta(minutes=31), SLOT - timedelta(minutes=30), SLOT - timedelta(minutes=32)),
    )
    m = attach_evidence(
        conn, "policy:BIS:demo-sub-001", "policy_export",
        EvidenceIn("dv_sub_demo", "BIS export rule (synthetic)", {}, "primary_confirmed", "o:sub"),
        links=[Link(NVDA, "regulated_party")], now=SLOT - timedelta(minutes=29),
    )  # fmt: skip
    return m.event_id


def test_ac61_supplement_run(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _event_with_evidence(conn)
    rec = RecordingSource()
    at = SLOT + timedelta(minutes=3)
    c = ctx(
        conn, provider, tmp_path, as_of=SLOT + timedelta(minutes=6), sources=[rec]
    )  # guard: no data later
    base = run_pipeline(conn, [NVDA], TARGETS, "live", SLOT, c)
    assert base.status in ("succeeded", "partial") and rec.polls == [SLOT - timedelta(days=1)]
    base_analysis = conn.execute("select * from event_analysis_versions order by analysis_version").fetchall()
    base_preds = {r["prediction_id"]: dict(r) for r in conn.execute("select * from predictions")}
    assert len(base_analysis) == 1 and base_preds

    sid, _ = submit(
        conn, "u1", p_input_kind="text", p_text="A friend says NVIDIA orders doubled (unverified, synthetic)."
    )
    verify_submission(conn, sid, pages(), SUB_AT)
    assert sub(conn, sid)["status"] == "unverified"
    with as_user(conn, "u1", "viewer"):
        r1 = conn.execute("select * from request_supplement_run(%s, %s)", (NVDA, [sid])).fetchone()
        r2 = conn.execute("select * from request_supplement_run(%s, %s)", (NVDA, [sid])).fetchone()
    assert r1["created"] and (r2["pipeline_run_id"], r2["created"]) == (r1["pipeline_run_id"], False)  # 2 min
    rid = r1["pipeline_run_id"]
    row = conn.execute(
        "select *, target_ids::text[] as target_ids, mode::text as mode, trigger_type::text as trigger_type from pipeline_runs where pipeline_run_id = %s",
        (rid,),
    ).fetchone()
    assert (row["mode"], row["trigger_type"], row["base_run_id"], row["submission_ids"]) == (
        "supplement", "user_supplement", base.pipeline_run_id, [sid],
    )  # fmt: skip
    # onto the synthetic clock (plumbing), then the worker's path adopts the queued row by its key
    key = orch.idempotency_key([NVDA], list(row["target_ids"]), at, "supplement", "u1")
    conn.execute(
        "update pipeline_runs set as_of = %s, idempotency_key = %s where pipeline_run_id = %s", (at, key, rid)
    )
    t0 = time.perf_counter()
    res = run_pipeline(
        conn, [NVDA], list(row["target_ids"]), "supplement", at, c, trigger_type="user_supplement",
        requested_by="u1", reuse_policy="force_recompute", base_run_id=base.pipeline_run_id, submission_ids=[sid],
    )  # fmt: skip
    assert time.perf_counter() - t0 < 30  # p95 target 30 s
    assert res.pipeline_run_id == rid and res.status in ("succeeded", "partial")
    assert rec.polls[-1] == SLOT  # incremental: only since the base watermark, covered sources not re-fetched
    # a new analysis version superseding the original; the original untouched
    new = conn.execute(
        "select * from event_analysis_versions where model_versions ->> 'supplement_run_id' = %s", (rid,)
    ).fetchone()
    assert new["supersedes_analysis_id"] == base_analysis[0]["analysis_id"]
    assert dict(conn.execute("select * from event_analysis_versions where analysis_id = %s",
                             (base_analysis[0]["analysis_id"],)).fetchone()) == dict(base_analysis[0])  # fmt: skip
    item = sub(conn, sid)["item_id"]
    steps = [s for s in new["reasoning_trace"] if item in (s["inputs"].get("item_ids") or [])]
    assert steps and all(s["kind"] == "gap" for s in steps)  # unverified: only a reasoning gap
    assert any("unverified" in s["conclusion"] for s in steps)
    assert (
        conn.execute("select count(*) n from event_evidence").fetchone()["n"] == 1
    )  # never evidence / features
    # new predictions: user_supplement, never primary; the original predictions unchanged
    preds = conn.execute(
        "select * from predictions where prediction_id = any(%s)", (res.outputs["prediction_ids"],)
    ).fetchall()
    assert preds and all(p["sampling_rule"] == "user_supplement" and not p["is_primary"] for p in preds)
    for pid, before in base_preds.items():
        assert (
            dict(conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone())
            == before
        )
    snap = conn.execute("select * from security_state_snapshots where trigger_ref = %s", (rid,)).fetchone()
    assert snap["trigger_type"] == "user_supplement" and new["analysis_id"] in snap["event_analysis_ids"]
    assert sub(conn, sid)["supplement_run_id"] == rid

    # visibility: the submitter and researchers see the results; other viewers only once the inputs are verified
    conn.execute("update predictions set display_tier = 'validated_public' where prediction_id = any(%s)",
                 (res.outputs["prediction_ids"],))  # fmt: skip
    open_level(
        conn, res.outputs["prediction_ids"]
    )  # viewers below see validated forecasts at their level (D-33)
    q = {
        "predictions": "select count(*) n from predictions where sampling_rule = 'user_supplement'",
        "snapshots": "select count(*) n from security_state_snapshots where trigger_type = 'user_supplement'",
        "analyses": "select count(*) n from event_analysis_versions where model_versions ? 'supplement_run_id'",
    }

    def seen(user: str, role: str) -> dict[str, int]:
        with as_user(conn, user, role, "selected_v3"):
            return {k: conn.execute(v).fetchone()["n"] for k, v in q.items()}

    assert all(seen("u2", "viewer")[k] == 0 for k in q)
    assert all(seen("u1", "viewer")[k] > 0 for k in q) and all(seen("r1", "researcher")[k] > 0 for k in q)
    conn.execute("update user_submissions set visibility = 'shared' where submission_id = %s", (sid,))
    assert all(seen("u2", "viewer")[k] > 0 for k in q)

    # the main line ignores the supplement: the next live run's snapshot and analysis carry no supplement marker
    main = run_pipeline(conn, [NVDA], TARGETS, "live", SLOT + timedelta(minutes=5), c)
    assert main.outputs["snapshot_ids"], [str(s["error"]) for s in main.steps if s["error"]]
    msnap = conn.execute(
        "select * from security_state_snapshots where snapshot_id = %s", (main.outputs["snapshot_ids"][0],)
    ).fetchone()
    assert (
        new["analysis_id"] not in msnap["event_analysis_ids"] and msnap["trigger_type"] != "user_supplement"
    )
    latest = conn.execute(
        "select * from event_analysis_versions order by analysis_version desc limit 1"
    ).fetchone()
    assert latest["model_versions"].get("supplement_run_id") is None


def test_supplement_request_rules(conn) -> None:  # type: ignore[no-untyped-def]
    def req(user: str, ids: list[str], force: bool = False, role: str = "viewer"):  # type: ignore[no-untyped-def]
        with as_user(conn, user, role):
            return conn.execute(
                "select * from request_supplement_run(%s, %s, %s)", (NVDA, ids, force)
            ).fetchone()

    leak, _ = submit(conn, "u1", p_url="https://blog.example.org/leak")
    pending, _ = submit(conn, "u1", p_url=MEDIA)
    verify_submission(conn, leak, pages(), SUB_AT)
    for ids in ([leak], [pending], []):
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            req("u1", ids)
    verify_submission(conn, pending, pages(), SUB_AT)
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        req("u2", [pending])  # someone else's submission
    with pytest.raises(psycopg.errors.InvalidParameterValue, match="no finished live run"):
        req("u1", [pending])
    dup, _ = submit(conn, "u2", p_url="https://www.reuters.com/technology/synthetic-nvda-orders?copy=1")
    conn.execute(
        "update user_submissions set status = 'duplicate', item_id = null where submission_id = %s", (dup,)
    )
    with pytest.raises(psycopg.errors.InvalidParameterValue, match="duplicate"):
        req("u2", [dup])


def test_worker_verifies_queued_submissions(conn) -> None:  # type: ignore[no-untyped-def]
    from sr.jobs.handlers import LiveContext, make_handlers
    from sr.jobs.worker import Worker

    sid, _ = submit(conn, "u1", p_url="https://www.reuters.com/plain")
    now = datetime.now(UTC) + timedelta(seconds=5)  # the job was queued at the real clock
    lc = LiveContext(None, {}, lambda: now, fetcher=pages())
    (rec,) = Worker(conn, make_handlers(lc), clock=lambda: now, worker_id="t").drain()
    assert rec.status == "succeeded" and sub(conn, sid)["status"] == "media_level"
    assert lc.log[-1] == {"job": "ingest_doc", "submission_id": sid, "status": "media_level"}
