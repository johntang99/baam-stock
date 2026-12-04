"""DP 2.09-2.10 onboarding stages 1-5 (AC-32; D-35; contract-0.7.5; OQ-64). SYNTHETIC SEC fixtures (fictional CIKs)
and a synthetic market-data history; the page functions are called as the `authenticated` role."""

from datetime import UTC, date, datetime, timedelta

import pandas as pd
import psycopg
import pytest

from sr.calendar import get_calendar
from sr.evidence.ingest import ingest
from sr.evidence.sources.base import RawDocument
from sr.evidence.sources.transport import ArchiveTransport
from sr.jobs.handlers import LiveContext, make_handlers
from sr.jobs.worker import Worker
from sr.llm.base import ListCallLogger
from sr.llm.profile import FakeProfileDrafter, locate
from sr.onboarding import resolve
from sr.onboarding.workflow import OnboardingContext, advance_onboarding
from tests.conftest import EVIDENCE_ARCHIVE
from tests.test_dataset import PEERS_ALL, synthetic_quotes
from tests.test_page_runs import as_user

NOW = datetime(2026, 12, 17, 23, 0, tzinfo=UTC)  # after the synthetic sessions 2026-12-01 .. 12-16
TRANSPORT = ArchiveTransport(EVIDENCE_ARCHIVE)


class SyntheticHistory:
    """Synthetic market-data history (NOT market data): minute bars from `minute_from` with a share of minutes
    dropped, a 1-second layer from tests.test_dataset (5-second rows) for the sample sessions."""

    synthetic = True

    def __init__(self, minute_from: date, drop_every: int = 0, second_from: datetime | None = None) -> None:
        self.minute_from, self.drop_every, self.second_from = minute_from, drop_every, second_from
        self._q = synthetic_quotes(["sec_tsm", *PEERS_ALL], seed=5)

    def minute_bar_times(self, security_id, start, end):  # type: ignore[no-untyped-def]
        parts = []
        for s in get_calendar().open_sessions(max(self.minute_from, start.date()), end.date()):
            if s.open_at and s.close_at and s.close_at <= end:
                parts.append(pd.date_range(s.open_at, s.close_at - timedelta(minutes=1), freq="1min"))
        idx = parts[0].append(parts[1:]) if parts else pd.DatetimeIndex([], tz="UTC")
        if self.drop_every:
            idx = idx[[i % self.drop_every != 0 for i in range(len(idx))]]
        return idx

    def second_history_start(self, security_id):  # type: ignore[no-untyped-def]
        return self.second_from

    def quotes_1s(self, ids, start, end):  # type: ignore[no-untyped-def]
        d = self._q
        return d[
            d["security_id"].isin(ids) & (d["ts"] >= pd.Timestamp(start)) & (d["ts"] <= pd.Timestamp(end))
        ].reset_index(drop=True)


def news(conn, storage, company_id: str, n_known: int, n_day: int) -> None:  # type: ignore[no-untyped-def]
    for i in range(n_known + n_day):
        known = i < n_known
        t = NOW - timedelta(days=30 - i)
        ingest(
            conn,
            RawDocument(
                source_id="src_company_ir",
                external_ref=f"{company_id}-news-{i}",
                title=f"news {i} (synthetic)",
                content=f"<p>synthetic news item {i} for {company_id}</p>".encode(),
                content_type="text/html",
                received_at=t,
                source_published_at=t - timedelta(minutes=2),
                source_published_precision="minute" if known else "day",
                subject_company_ids=(company_id,),
            ),
            t,
            storage,
        )


def ctx(storage, history=None) -> OnboardingContext:  # type: ignore[no-untyped-def]
    return OnboardingContext(TRANSPORT, history, FakeProfileDrafter(ListCallLogger()), storage)


def worker(conn, octx: OnboardingContext) -> Worker:  # type: ignore[no-untyped-def]
    lc = LiveContext(store=None, prev_close={}, clock=lambda: NOW, onboarding=octx)
    h = {k: v for k, v in make_handlers(lc).items() if k == "onboarding_step"}
    return Worker(conn, h, clock=lambda: NOW, worker_id="t")


def stage(conn, oid: str) -> str:  # type: ignore[no-untyped-def]
    return conn.execute("select stage from onboarding_requests where onboarding_id = %s", (oid,)).fetchone()[
        "stage"
    ]


def item(conn, oid: str, name: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    cl = conn.execute(
        "select checklist from onboarding_requests where onboarding_id = %s", (oid,)
    ).fetchone()["checklist"]
    return next(c for c in cl if c["item"] == name)


# ---------------------------------------------------------------- stage 1
def test_resolve_cases() -> None:
    r = resolve.resolve("tsm", TRANSPORT)
    assert (r.status, r.cik, r.exchange, r.security_type, r.industry_template) == (
        "resolved",
        "0009999101",
        "XNYS",
        "adr",
        "semiconductor",
    )
    assert resolve.resolve("SYNX", TRANSPORT).security_type == "common"
    assert resolve.resolve("DUPE", TRANSPORT).status == "ambiguous"
    assert resolve.resolve("OTCX", TRANSPORT).status == "unsupported_exchange"
    assert resolve.resolve("NOPE", TRANSPORT).status == "not_found"


def test_profile_quotes_must_be_verbatim() -> None:
    items, missing = locate(
        "Our largest customers are X.",
        [
            {"field": "customer", "value": "X", "quote": "Our largest customers are X."},
            {"field": "customer", "value": "Y", "quote": "made up"},
        ],
    )
    assert len(items) == 1 and missing


def test_new_ticker_gets_inactive_drafts(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding('synx', 'batch2')").fetchone()["onboarding_id"]
    worker(conn, ctx(doc_storage)).drain()
    assert (
        stage(conn, oid) == "profile_review"
    )  # identifiers resolved, then the profile draft waits for review
    sec = conn.execute("select * from securities where security_id = 'sec_synx'").fetchone()
    assert sec["coverage_tier"] == "inactive" and sec["primary_exchange"] == "XNAS"
    d = item(conn, oid, "profile")
    assert d["status"] == "todo" and d["detail"]["draft"]["items"]  # drafted with quotes, not approved
    calls = conn.execute("select purpose, status from llm_calls").fetchall()
    assert calls == [] or all(c["purpose"] == "draft_profile" for c in calls)


def test_unresolvable_ticker_blocks(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding('DUPE', 'peer_only')").fetchone()["onboarding_id"]
    worker(conn, ctx(doc_storage)).drain()
    r = conn.execute(
        "select stage, blocked_reason from onboarding_requests where onboarding_id = %s", (oid,)
    ).fetchone()
    assert r["stage"] == "blocked" and "ambiguous" in r["blocked_reason"]
    assert (
        conn.execute("select kind from alerts where ref = %s", (oid,)).fetchone()["kind"]
        == "onboarding_blocked"
    )


def test_manual_block_alert_is_english(conn) -> None:  # type: ignore[no-untyped-def]
    """0022: a researcher's manual block writes the same English alert as the worker's automatic block."""
    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding('DUPE', 'peer_only')").fetchone()["onboarding_id"]
        conn.execute("select block_onboarding(%s, %s)", (oid, "waiting for a vendor sample"))
    msg = conn.execute("select message from alerts where ref = %s", (oid,)).fetchone()["message"]
    assert msg == "DUPE onboarding blocked: waiting for a vendor sample"


# ---------------------------------------------------------------- AC-32
def _to_validation(conn, doc_storage, history) -> str:  # type: ignore[no-untyped-def]
    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding('TSM', 'batch2')").fetchone()["onboarding_id"]
    w = worker(conn, ctx(doc_storage, history))
    w.drain()
    assert stage(conn, oid) == "profile_review"
    draft = item(conn, oid, "profile")["detail"]["draft"]["profile"]
    with as_user(conn, "r1", "researcher"):
        pid = conn.execute(
            "select approve_onboarding_profile(%s, %s::jsonb) as p", (oid, psycopg.types.json.Jsonb(draft))
        ).fetchone()["p"]
        conn.execute("select request_onboarding_advance(%s)", (oid,))
    assert pid == "cpv_tsm_v1" or pid.startswith("cpv_tsm_v")
    w.drain()
    return oid


def test_ac32_tsm_blocked_below_d35_then_waived(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    news(conn, doc_storage, "co_tsm", n_known=8, n_day=2)  # 80 % known < 90 %
    hist = SyntheticHistory(date(2023, 6, 1), second_from=datetime(2025, 6, 1, tzinfo=UTC))
    oid = _to_validation(conn, doc_storage, hist)
    r = conn.execute("select * from onboarding_requests where onboarding_id = %s", (oid,)).fetchone()
    rep = r["backfill_report"]
    assert set(rep) >= {
        "years",
        "coverage_pct",
        "qualifying_quote_pct",
        "sync_success_pct",
        "news_time_known_pct",
    }
    assert all(
        rep[k] is not None
        for k in ("years", "coverage_pct", "qualifying_quote_pct", "sync_success_pct", "news_time_known_pct")
    )
    assert (
        rep["years"] >= 3
        and rep["coverage_pct"] == 100.0
        and rep["news_time_known_pct"] == 80.0
        and rep["synthetic"] is True
    )
    assert r["stage"] == "blocked" and "news with known time precision 80.0% < 90.0%" in r["blocked_reason"]
    assert "D-32" in r["blocked_reason"]  # no approved extraction prompt yet (1.18)
    assert r["benchmark_version_id"] == "bmv_semis_peer_ex_tsm_v1" and r["cik"] == "0009999101"
    assert (
        item(conn, oid, "news_time")["status"] == "failed"
        and item(conn, oid, "quote_quality")["status"] == "done"
    )

    # only an admin may waive, with a reason; the waiver is audited
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_user(conn, "r1", "researcher"):
        conn.execute("select waive_onboarding_item(%s, 'news_time', 'ok')", (oid,))
    with pytest.raises(psycopg.errors.InvalidParameterValue), as_user(conn, "a1", "admin"):
        conn.execute("select waive_onboarding_item(%s, 'news_time', '  ')", (oid,))
    with pytest.raises(psycopg.errors.InvalidParameterValue), as_user(conn, "r1", "researcher"):
        conn.execute("select unblock_onboarding(%s)", (oid,))  # failed items remain
    with as_user(conn, "a1", "admin"):
        for it in ("news_time", "llm_spotcheck"):
            conn.execute(
                "select waive_onboarding_item(%s, %s, %s)",
                (oid, it, f"{it}: accepted for the synthetic test"),
            )
    a = conn.execute(
        "select * from onboarding_audit where onboarding_id = %s and action = 'item_waived' order by at",
        (oid,),
    ).fetchall()
    assert [(x["item"], x["actor"], x["detail"]["previous_status"]) for x in a] == [
        ("news_time", "a1", "failed"),
        ("llm_spotcheck", "a1", "failed"),
    ]
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("delete from onboarding_audit where audit_id = %s", (a[0]["audit_id"],))  # append-only
    with as_user(conn, "r1", "researcher"):
        back = conn.execute("select unblock_onboarding(%s) as s", (oid,)).fetchone()["s"]
    assert back == "data_validated"
    res = advance_onboarding(conn, oid, ctx(doc_storage, hist), "r1", NOW)
    assert (
        res.outcome == "advanced" and stage(conn, oid) == "training"
    )  # stages 6-8: test_onboarding_training
    assert item(conn, oid, "news_time")["status"] == "waived"
    acts = [
        x["action"]
        for x in conn.execute(
            "select action from onboarding_audit where onboarding_id = %s order by at", (oid,)
        )
    ]
    assert acts[0] == "created" and "profile_approved" in acts and "blocked" in acts and "unblocked" in acts


def test_ac32_history_gates(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    news(conn, doc_storage, "co_tsm", n_known=10, n_day=0)
    hist = SyntheticHistory(
        date(2025, 1, 2), drop_every=10, second_from=None
    )  # < 3 years, 90 % coverage, no 1 s
    oid = _to_validation(conn, doc_storage, hist)
    r = conn.execute(
        "select stage, blocked_reason from onboarding_requests where onboarding_id = %s", (oid,)
    ).fetchone()
    assert r["stage"] == "blocked"
    for part in ("minute data", "< 3.0 years", "second data None years", "coverage 90.0% < 95.0%"):
        assert part in r["blocked_reason"], part
    assert "news with known time precision" not in r["blocked_reason"]  # 100 % known passes


def test_page_functions_check_roles(conn) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_user(conn, "u1", "viewer"):
        conn.execute("select * from create_onboarding('TSM', 'batch2')")
    with as_user(conn, "r1", "researcher"):
        a = conn.execute("select * from create_onboarding('tsm', 'batch2')").fetchone()
        b = conn.execute("select * from create_onboarding('TSM', 'batch2')").fetchone()
        assert a["created"] and not b["created"] and a["onboarding_id"] == b["onboarding_id"]
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            conn.execute("select * from create_onboarding('not a ticker', 'batch2')")
    with as_user(conn, "u1", "viewer"):
        assert (
            conn.execute("select count(*) as n from onboarding_audit").fetchone()["n"] == 0
        )  # researcher+ only


def test_rows_match_the_contract(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    """Stored onboarding rows and audit rows validate against the JSON Schemas (contract-0.7.5)."""
    import json

    from tests.test_contracts import validator

    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding('SYNX', 'batch2')").fetchone()["onboarding_id"]
    worker(conn, ctx(doc_storage)).drain()
    row = conn.execute(
        "select to_jsonb(o) as j from onboarding_requests o where onboarding_id = %s", (oid,)
    ).fetchone()["j"]
    errs = list(validator("onboarding_requests").iter_errors(json.loads(json.dumps(row))))
    assert not errs, [e.message for e in errs]
    conn.execute(
        "set time zone 'UTC'"
    )  # to_jsonb renders timestamps in the session zone; the contract wants Z
    for a in conn.execute("select to_jsonb(a) as j from onboarding_audit a where onboarding_id = %s", (oid,)):
        j = json.loads(json.dumps(a["j"]))
        j["at"] = j["at"].replace("+00:00", "Z")
        errs = list(validator("onboarding_audit").iter_errors(j))
        assert not errs, [e.message for e in errs]
