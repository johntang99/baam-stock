"""Industry templates and cross-industry reading of one event (DP 2.23; D-42; AC-50; OQ-68).

The same event is read separately for every security through that company's industry template (the profile in
force at as_of): `config/cross_industry.yaml` maps template -> event category -> rule (kind, exposure dimension,
channel, wording). A template without a rule for the category gives `needs_review`; nothing is copied from another
industry's reading. Records are per security and computed independently.

Template test companies (`config/test_companies.yaml`, SYNTHETIC) are `inactive` securities: they are read for
every event of a category their template enables, but never enter the first-release list, the monitor, predictions
or scoring (D-03).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sr.config import load
from sr.db import Conn
from sr.events.exposure import profile_at

TEST_PROFILE_FROM = datetime(2026, 11, 26, tzinfo=UTC)


@dataclass(frozen=True)
class Reading:
    security_id: str
    industry_template: str
    rule: dict[str, Any]
    from_default: bool


def template(template_id: str) -> dict[str, Any]:
    tpl = load("industry_templates")["templates"]
    if template_id not in tpl:
        raise KeyError(f"unknown industry_template {template_id}")
    return dict(tpl[template_id])


def enabled(template_id: str, category: str) -> bool:
    return category in template(template_id)["event_types_enabled"]


def rule_for(template_id: str, category: str) -> tuple[dict[str, Any], bool]:
    """(rule, from_default) — the template's own rule for this category, else the needs_review default."""
    cfg = load("cross_industry")
    r = (cfg["rules"].get(template_id) or {}).get(category)
    if r is None:
        return dict(cfg["default"]), True
    dim = r.get("exposure_dimension")
    if dim is not None and dim not in template(template_id)["exposure_dimensions"]:
        raise ValueError(f"{template_id}/{category}: {dim} is not an exposure dimension of the template")
    return dict(r), False


def template_of(conn: Conn, security_id: str, as_of: datetime) -> str | None:
    co = conn.execute("select company_id from securities where security_id = %s", (security_id,)).fetchone()
    if co is None:
        return None
    prof = profile_at(conn, co["company_id"], as_of)
    return str(prof["industry_template"]) if prof else None


def reading(conn: Conn, security_id: str, category: str, as_of: datetime) -> Reading | None:
    tid = template_of(conn, security_id, as_of)
    if tid is None:
        return None
    rule, dflt = rule_for(tid, category)
    return Reading(security_id, tid, rule, dflt)


def template_test_readings(conn: Conn, category: str, as_of: datetime) -> list[Reading]:
    """Readings for the configured template test securities whose template enables this category."""
    out = []
    for sid in load("cross_industry")["test_securities"]:
        r = reading(conn, sid, category, as_of)
        if r is not None and enabled(r.industry_template, category):
            out.append(r)
    return out


DIRECT_RELATIONS = ("subject", "regulated_party", "acquirer", "target")


def impact_record(
    r: Reading,
    fact: str,
    evidence_ids: list[str],
    relation: str | None = None,
    specific_exposure: str | None = None,
) -> dict[str, Any]:
    """One impact entry (DC event_analysis_versions.impact) from this security's own template rule.

    A direct-exposure rule applies only when the security is itself a party (`DIRECT_RELATIONS`); a security linked
    through the sector or its supply chain gets `indirect_exposure` on that link's channel instead.
    """
    kind, channel, exposure = r.rule["kind"], r.rule["channel"], r.rule["exposure"]
    if kind == "direct_exposure" and relation is not None and relation not in DIRECT_RELATIONS:
        kind = "indirect_exposure"
        channel = load("exposure")["channels"][relation]["channel"]
        exposure = specific_exposure or exposure
    elif specific_exposure and kind == "direct_exposure":
        exposure = f"{exposure} ({specific_exposure})"
    return {
        "fact": fact,
        "exposure": exposure,
        "channel": channel,
        "relation": relation,
        "direction": r.rule.get("direction", "unknown"),
        "horizon": r.rule["horizon"],
        "evidence_ids": sorted(evidence_ids),
        "industry_template": r.industry_template,
        "exposure_dimension": r.rule.get("exposure_dimension"),
        "interpretation": kind,
        "rule_version": load("cross_industry")["version"],
    }


def ensure_test_companies(conn: Conn) -> list[str]:
    """Insert the SYNTHETIC template test companies (inactive securities + v1 profile); idempotent."""
    cfg = load("test_companies")
    made = []
    for c in cfg["companies"]:
        t = template(c["industry_template"])
        conn.execute(
            """insert into companies (company_id, legal_name, cik, sector, industry, fiscal_calendar, row_version)
               values (%s, %s, null, %s, %s, '{}', 1) on conflict (company_id) do nothing""",
            (c["company_id"], c["legal_name"], c["sector"], c["industry"]),
        )
        cur = conn.execute(
            """insert into securities (security_id, company_id, security_type, primary_exchange, currency, coverage_tier)
               values (%s, %s, 'common', %s::exchange_code, 'USD', 'inactive') on conflict (security_id) do nothing""",
            (c["security_id"], c["company_id"], c["exchange"]),
        )
        if cur.rowcount:
            made.append(c["security_id"])
        conn.execute(
            """insert into company_profile_versions (profile_version_id, company_id, version, effective_from,
                   key_metrics, exposures, official_sources, priority_rules_version, industry_template, valuation_peers)
               values (%s, %s, 1, %s, %s, '{}', %s, 'prio-0.1', %s::industry_template, '{}')
               on conflict do nothing""",
            (
                f"cpv_{c['company_id'][3:]}_v1",
                c["company_id"],
                TEST_PROFILE_FROM,
                t["key_metrics_default"],
                json.dumps(t["official_sources_default"]),
                c["industry_template"],
            ),
        )
    return made
