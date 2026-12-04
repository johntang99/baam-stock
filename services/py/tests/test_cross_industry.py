"""DP 2.23 industry templates + cross-industry policy reading (D-42; AC-50; OQ-68). SYNTHETIC data and companies."""

from datetime import UTC, datetime

import pytest

from sr.config import load
from sr.events.cross_industry import (
    Reading,
    ensure_test_companies,
    impact_record,
    reading,
    rule_for,
    template,
    template_test_readings,
)
from sr.events.exposure import read_through_links
from sr.events.policy import process_policy_document
from sr.evidence.ingest import ingest_all
from sr.evidence.sources.federal_register import FederalRegisterSource
from sr.evidence.sources.transport import ArchiveTransport
from tests.conftest import EVIDENCE_ARCHIVE

POLICY_ASOF = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)
CATEGORIES = {
    "earnings_guidance", "customer_demand", "policy_export", "executive_change", "accounting_audit",
    "product_supply", "macro_rates", "competition", "litigation_regulatory", "capital_estimates",
    "trading_structure", "m_and_a", "investment_contract", "license_policy",
}  # fmt: skip


def test_templates_are_filled_and_consistent() -> None:
    tpl = load("industry_templates")
    assert tpl["version"] == 2
    for tid, t in tpl["templates"].items():
        assert t["event_types_enabled"], f"{tid}: OQ-09 left empty"
        assert set(t["event_types_enabled"]) <= CATEGORIES, tid
    assert template("generic")["key_metrics_default"]
    for tid, rules in load("cross_industry")["rules"].items():
        for cat in rules:
            assert cat in CATEGORIES
            rule_for(tid, cat)  # raises when a rule names a dimension the template does not have


def test_rule_lookup_falls_back_to_needs_review() -> None:
    r, dflt = rule_for("generic", "policy_export")
    assert dflt and r["kind"] == "needs_review"
    r, dflt = rule_for("bank", "policy_export")
    assert not dflt and r["kind"] == "no_direct_exposure" and r["exposure_dimension"] == "credit"
    with pytest.raises(KeyError):
        template("insurance")


def test_records_follow_their_own_rule() -> None:
    semi = Reading("sec_x", "semiconductor", rule_for("semiconductor", "policy_export")[0], False)
    bank = Reading("sec_y", "bank", rule_for("bank", "policy_export")[0], False)
    a = impact_record(semi, "Rule: X", ["evd_1"], "regulated_party", "先进计算出口许可")
    b = impact_record(bank, "Rule: X", ["evd_1"])
    assert a["interpretation"] == "direct_exposure" and a["channel"] == "revenue_exposure"
    assert "Revenue exposure" in a["exposure"] and "先进计算出口许可" in a["exposure"]
    assert b["interpretation"] == "no_direct_exposure" and b["exposure"].startswith("No direct exposure")
    # a sector-wide link under a direct rule is indirect, on the link's own channel
    c = impact_record(semi, "Rule: X", ["evd_1"], "sector_wide", "行业通知")
    assert (
        c["interpretation"] == "indirect_exposure"
        and c["channel"] == "sector"
        and c["exposure"] == "行业通知"
    )


@pytest.fixture
def fr_versions(conn, doc_storage) -> dict[str, str]:  # type: ignore[no-untyped-def]
    docs = FederalRegisterSource(ArchiveTransport(EVIDENCE_ARCHIVE)).poll(datetime(2026, 12, 1, tzinfo=UTC))
    res = ingest_all(conn, docs, storage=doc_storage)
    return {d.external_ref: r.doc_version_id for d, r in zip(docs, res, strict=True)}


def test_ac50_export_control_read_per_industry(conn, doc_storage, fr_versions) -> None:  # type: ignore[no-untyped-def]
    assert set(ensure_test_companies(conn)) == {"sec_test_bank", "sec_test_biotech"}
    assert ensure_test_companies(conn) == []  # idempotent
    out = process_policy_document(
        conn, fr_versions["2026-91234"], POLICY_ASOF, POLICY_ASOF, storage=doc_storage
    )
    rows = {
        r["security_id"]: r
        for r in conn.execute(
            "select security_id, impact, model_versions from event_analysis_versions where event_id = %s",
            (out.event_id,),
        ).fetchall()
    }
    assert set(rows) == {"sec_nvda", "sec_amd", "sec_avgo", "sec_mu", "sec_test_bank", "sec_test_biotech"}
    chip, bank = rows["sec_nvda"]["impact"][0], rows["sec_test_bank"]["impact"][0]
    assert chip["industry_template"] == "semiconductor" and chip["exposure_dimension"] == "export_controls"
    assert chip["interpretation"] == "direct_exposure" and "Revenue exposure" in chip["exposure"]
    assert bank["industry_template"] == "bank" and bank["interpretation"] == "no_direct_exposure"
    assert "No direct exposure" in bank["exposure"] and bank["channel"] == "no_direct_exposure"
    assert rows["sec_avgo"]["impact"][0]["interpretation"] == "indirect_exposure"  # sector_wide link
    assert rows["sec_test_biotech"]["impact"][0]["interpretation"] == "no_direct_exposure"
    for k in ("exposure", "channel", "exposure_dimension", "horizon"):
        assert chip[k] != bank[k], k  # independent readings, not one copied to the other
    assert rows["sec_test_bank"]["model_versions"]["industry_template"] == "bank"

    # the bank test company is not in the first-release list, gets no link, no snapshot, no prediction
    tier = conn.execute("select coverage_tier from securities where security_id = 'sec_test_bank'").fetchone()
    assert tier["coverage_tier"] == "inactive"
    pilot = {
        r["security_id"]
        for r in conn.execute("select security_id from securities where coverage_tier = 'pilot'")
    }
    assert "sec_test_bank" not in pilot
    links = {
        r["security_id"]
        for r in conn.execute(
            "select security_id from event_security_links where event_id = %s", (out.event_id,)
        )
    }
    assert "sec_test_bank" not in links
    assert all(
        lk.security_id != "sec_test_bank" for lk in read_through_links(conn, out.event_id, POLICY_ASOF)
    )
    for t in ("predictions", "security_state_snapshots"):
        n = conn.execute(f"select count(*) n from {t} where security_id like 'sec_test_%%'").fetchone()["n"]  # noqa: S608
        assert n == 0, t


def test_no_topic_no_test_readings(conn, doc_storage, fr_versions) -> None:  # type: ignore[no-untyped-def]
    ensure_test_companies(conn)
    out = process_policy_document(
        conn, fr_versions["2026-91411"], POLICY_ASOF, POLICY_ASOF, storage=doc_storage
    )
    assert out.published == []  # nothing matched for the pilots -> the test companies are not read either


def test_template_reading_is_point_in_time(conn) -> None:  # type: ignore[no-untyped-def]
    ensure_test_companies(conn)
    before = datetime(2026, 11, 25, tzinfo=UTC)  # the test profiles take effect 2026-11-26
    assert reading(conn, "sec_test_bank", "policy_export", before) is None
    assert template_test_readings(conn, "policy_export", before) == []
    now = template_test_readings(conn, "policy_export", POLICY_ASOF)
    assert {r.security_id: r.industry_template for r in now} == {
        "sec_test_bank": "bank",
        "sec_test_biotech": "biotech",
    }
    # a category the template does not enable is not read (biotech has no macro_rates)
    assert [r.security_id for r in template_test_readings(conn, "macro_rates", POLICY_ASOF)] == [
        "sec_test_bank"
    ]
