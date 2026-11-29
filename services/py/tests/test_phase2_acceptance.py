"""DP 2.16 Phase 2 acceptance: the clauses no earlier test covered on its own (docs/acceptance/phase2.md).

- AC-34: with new evidence a page run makes a new snapshot and new forecasts, published before their t0 quote.
- AC-35: live single-security run time p95 <= 90 s (t0 waiting excluded).
- AC-61: supplement run time p95 <= 30 s over several runs.
SYNTHETIC data (虚构); times are wall-clock on the synthetic fixture, not production hardware.
"""

import math
import time
from datetime import timedelta

import pytest

from sr.evidence.sources.base import RawDocument
from sr.forecast.publish import attach_t0
from sr.pipeline.orchestrator import run_pipeline
from sr.snapshot.builder import benchmark_version
from sr.submissions.verify import verify_submission
from tests.test_collection_reasoning import doc
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import DAY, NVDA, SLOT, evaluated
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx
from tests.test_submissions import SUB_AT, _event_with_evidence, pages, submit

TARGETS = ["regular_60m", "regular_60m_move"]


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=21))


def p95(xs: list[float]) -> float:
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


class OneDoc:
    """A source that has one new SYNTHETIC filing."""

    source_id = "src_sec_edgar"

    def __init__(self, d: RawDocument) -> None:
        self.d, self.failures = d, []

    def poll(self, since_utc):  # type: ignore[no-untyped-def]
        return [self.d]


def test_ac34_new_evidence_gives_new_snapshot_and_forecasts(conn, provider, tmp_path, doc_storage) -> None:  # type: ignore[no-untyped-def]
    first = run_pipeline(
        conn, [NVDA], TARGETS, "replay", SLOT, ctx(conn, provider, tmp_path), requested_by="u_a"
    )
    same = run_pipeline(
        conn, [NVDA], TARGETS, "replay", SLOT, ctx(conn, provider, tmp_path), requested_by="u_b"
    )
    assert same.outputs["reused"] is True and same.outputs["snapshot_ids"] == first.outputs["snapshot_ids"]
    new_doc = doc("src_sec_edgar", "8k-synthetic", "NVIDIA files an 8-K on a new customer agreement (synthetic).",
                  SLOT - timedelta(seconds=30), subjects=("co_nvda",))  # fmt: skip
    c = ctx(conn, provider, tmp_path, sources=[OneDoc(new_doc)])
    c.storage = doc_storage
    third = run_pipeline(conn, [NVDA], TARGETS, "replay", SLOT, c, requested_by="u_c")
    assert third.outputs["reused"] is False
    assert third.outputs["snapshot_ids"] != first.outputs["snapshot_ids"]  # evidence watermark moved
    new = set(third.outputs["prediction_ids"]) - set(first.outputs["prediction_ids"])
    assert len(new) == 2
    _, w = benchmark_version(conn, NVDA, DAY)
    q = evaluated(provider, conn, SLOT, SLOT + timedelta(minutes=2))
    for pid in new:
        assert attach_t0(conn, pid, q, w, SLOT + timedelta(minutes=2)).status == "attached"
    rows = conn.execute(
        """select p.published_at, q.quote_ts from predictions p join reference_quotes q on q.quote_id = p.t0_quote_id
            where p.prediction_id = any(%s)""",
        (list(new),),
    ).fetchall()
    assert len(rows) == 2 and all(r["published_at"] < r["quote_ts"] for r in rows)


def test_ac35_live_single_security_p95_within_90s(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    c = ctx(conn, provider, tmp_path, as_of=SLOT + timedelta(minutes=12))
    took = []
    for i in range(10):
        t0 = time.perf_counter()
        r = run_pipeline(conn, [NVDA], TARGETS, "live", SLOT + timedelta(minutes=i), c, requested_by=f"u{i}",
                         reuse_policy="force_recompute")  # fmt: skip
        took.append(time.perf_counter() - t0)
        assert r.status in ("succeeded", "partial") and not r.outputs["reused"]
    assert p95(took) <= 90, took


def test_ac61_supplement_p95_within_30s(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _event_with_evidence(conn)
    c = ctx(conn, provider, tmp_path, as_of=SLOT + timedelta(minutes=12))
    base = run_pipeline(conn, [NVDA], TARGETS, "live", SLOT, c)
    sid, _ = submit(conn, "u1", p_input_kind="text", p_text="NVIDIA demand note (synthetic).")
    verify_submission(conn, sid, pages(), SUB_AT)
    with as_user(conn, "u1", "viewer"):  # the page path accepts it (rate limit / rules in the database)
        assert conn.execute("select * from request_supplement_run(%s, %s)", (NVDA, [sid])).fetchone()[
            "created"
        ]
    took = []
    for i in range(6):
        t0 = time.perf_counter()
        r = run_pipeline(conn, [NVDA], TARGETS, "supplement", SLOT + timedelta(minutes=3 + i), c, requested_by="u1",
                         base_run_id=base.pipeline_run_id, submission_ids=[sid])  # fmt: skip
        took.append(time.perf_counter() - t0)
        assert r.status in ("succeeded", "partial") and r.outputs["prediction_ids"]
    assert p95(took) <= 30, took
