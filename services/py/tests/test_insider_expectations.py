"""DP 2.21 Form 4 and the expectation revision chain (AC-48; OQ-67). SYNTHETIC fixtures (虚构 issuer and insider)."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sr.events import expectation_store as es
from sr.evidence.form4 import parse
from sr.evidence.ingest import ingest_all
from sr.evidence.insider import insider_display, insider_evidence, insider_features, store_form4
from sr.evidence.sources.sec import SecEdgarSource
from sr.evidence.sources.transport import ArchiveTransport
from sr.timeguard import LookaheadError
from tests.conftest import EVIDENCE_ARCHIVE

FORM4 = EVIDENCE_ARCHIVE / "www.sec.gov/Archives/edgar/data/9999001/000999900126000103/form4.xml"
ACCEPTED = datetime(2026, 11, 20, 23, 1, tzinfo=UTC)  # EDGAR acceptanceDateTime 18:01 ET (OQ-25 reading)
RECEIVED = datetime(2026, 11, 20, 23, 1, 40, tzinfo=UTC)


def test_parse_codes_roles_and_plan_flags() -> None:
    tx = parse(FORM4.read_bytes())
    assert [(t.seq, t.transaction_code, t.is_10b5_1) for t in tx] == [
        ("n1", "P", False),
        ("n2", "S", True),  # footnote names a 10b5-1 plan
        ("n3", "S", False),
        ("n4", "A", False),
        ("n5", "F", False),
        ("d1", "M", False),
    ]
    assert tx[0].insider_role == "CFO/Director" and tx[0].issuer_cik == "0009999001"
    assert tx[1].price == pytest.approx(180.5) and tx[1].shares == 10000
    no_box = FORM4.read_bytes().replace(b"<aff10b5One>0</aff10b5One>", b"")
    assert [t.is_10b5_1 for t in parse(no_box)][:3] == [None, True, None]  # unknown without the checkbox
    with pytest.raises(ValueError):
        parse(b"<html/>")


@pytest.fixture
def stored(conn, doc_storage):  # type: ignore[no-untyped-def]
    src = SecEdgarSource(
        {"0009999001": "co_nvda"},
        ArchiveTransport(EVIDENCE_ARCHIVE),
        forms=["4"],
        source_id="src_sec_edgar_form4",
    )
    docs = src.poll(datetime(2026, 11, 1, tzinfo=UTC))
    assert (
        len(docs) == 1
        and docs[0].source_id == "src_sec_edgar_form4"
        and docs[0].source_published_at == ACCEPTED
    )
    dv = ingest_all(conn, docs, now=RECEIVED, storage=doc_storage)[0].doc_version_id
    with pytest.raises(LookaheadError):
        store_form4(conn, dv, RECEIVED - timedelta(seconds=1), doc_storage)  # not available yet
    ids = store_form4(conn, dv, RECEIVED + timedelta(minutes=1), doc_storage)
    assert store_form4(conn, dv, RECEIVED + timedelta(minutes=2), doc_storage) == []  # idempotent
    return ids


def test_ac48_only_open_market_non_plan_trades_count(conn, stored) -> None:  # type: ignore[no-untyped-def]
    assert len(stored) == 6
    r = conn.execute(
        "select filed_at, available_at, security_id from insider_transactions limit 1"
    ).fetchone()
    assert r["filed_at"] == ACCEPTED and r["available_at"] == RECEIVED and r["security_id"] == "sec_nvda"
    t = RECEIVED + timedelta(hours=1)
    shown = insider_display(conn, "sec_nvda", t)
    assert [(x["transaction_code"], x["counts"]) for x in shown] == [
        ("P", True),
        ("S", False),
        ("S", True),
        ("A", False),
        ("F", False),
        ("M", False),
    ]  # A/M/F and the plan sale are shown only
    ev = insider_evidence(conn, "sec_nvda", t)
    assert [e["txn_id"].split("_")[-1] for e in ev] == ["n1", "n3"]
    assert (
        "bought 2,000 shares on the open market" in ev[0]["claim"]
        and ev[0]["accession_no"] == "0009999001-26-000103"
    )
    f = insider_features(conn, "sec_nvda", t)
    assert (f["n_buys"], f["n_sells"], f["net_shares"]) == (1, 1, -1000)
    assert f["net_value_usd"] == pytest.approx(2000 * 175 - 3000 * 181)
    assert (
        insider_features(conn, "sec_nvda", RECEIVED - timedelta(seconds=1))["n_sells"] == 0
    )  # point in time
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update insider_transactions set shares = 0")


def snap(v: float | None, at: datetime, lo: float | None = None, hi: float | None = None, **kw) -> dict:  # type: ignore[no-untyped-def,type-arg]
    return {
        "company_id": "co_nvda",
        "metric": "revenue",
        "fiscal_period": "FY2027Q4",
        "value": v,
        "range_low": lo,
        "range_high": hi,
        "unit": "USD",
        "accounting_basis": "gaap",
        "expectation_type": "analyst_consensus",
        "snapshot_as_of": at,
        "snapshot_precision": "minute",
        "available_at": at + timedelta(minutes=5),
        "source_id": "src_sec_edgar",
    } | kw


def test_ac48_expectation_revision_chain(conn) -> None:  # type: ignore[no-untyped-def]
    t1, t2, t3 = (datetime(2026, 11, d, 21, tzinfo=UTC) for d in (1, 10, 20))
    a = es.record(conn, snap(60e9, t1))
    b = es.record(conn, snap(62e9, t2))
    c = es.record(conn, snap(63e9, t3))
    g = es.record(conn, snap(None, t2, 63.7e9, 66.3e9, expectation_type="company_guidance"))  # its own chain
    assert [r["exp_id"] for r in es.chain(conn, c)] == [a, b, c]
    assert es.chain(conn, g)[0]["revision_of_exp_id"] is None
    mid = t2 + timedelta(days=1)
    assert es.as_of(conn, "co_nvda", "revenue", "FY2027Q4", mid)["exp_id"] == b  # the version known then
    assert es.as_of(conn, "co_nvda", "revenue", "FY2027Q4", t1) is None  # not yet available (5 min lag)
    rv = es.revision(conn, "co_nvda", "revenue", "FY2027Q4", mid)
    assert rv is not None and rv["previous_exp_id"] == a and rv["change"] == pytest.approx(2e9)
    with pytest.raises(LookaheadError):
        es.read(conn, c, mid)
    with pytest.raises(ValueError, match="not newer"):
        es.record(conn, snap(61e9, t2 - timedelta(days=1)))  # out of order would fork the chain
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update expectation_snapshots set value = 1 where exp_id = %s", (a,))
    rows = es.snapshots_for(conn, "co_nvda", mid)
    assert {r["exp_id"] for r in rows} == {a, b, g}
