"""Stage 2 · profile draft (DP 2.09; MP §3 A row 2; OQ-64).

Fetches the latest annual report (10-K / 20-F) listed in the company's SEC submissions, ingests it as evidence
(so the draft and the LLM call point to a document version), asks the profile drafter for items with verbatim
quotes, and returns a draft for human review. Nothing here writes a company profile: the reviewer's approval does
(`approve_onboarding_profile`). Without an annual report, or when the call is rejected, the draft carries the
template defaults only and says why.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sr.config import load
from sr.db import Conn
from sr.evidence.hashing import normalized_text
from sr.evidence.ingest import ingest
from sr.evidence.sources.base import RawDocument
from sr.evidence.sources.sec import parse_acceptance
from sr.evidence.sources.transport import Transport
from sr.evidence.storage import LocalDocStorage
from sr.llm.profile import ProfileDrafter


def latest_annual_report(transport: Transport, cik: str) -> dict[str, Any] | None:
    cfg = load("onboarding")
    sub = json.loads(transport.get(cfg["resolve"]["submissions_url"].format(cik=cik)))
    rec = sub.get("filings", {}).get("recent", {})
    forms = set(cfg["profile"]["annual_forms"])
    best = None
    for i, form in enumerate(rec.get("form", [])):
        if form in forms and (best is None or rec["filingDate"][i] > rec["filingDate"][best]):
            best = i
    if best is None:
        return None
    acc = rec["accessionNumber"][best]
    url = load("evidence")["sec_edgar"]["archive_url"].format(
        cik_int=int(cik), accession_nodash=acc.replace("-", ""), primary_document=rec["primaryDocument"][best]
    )
    return {
        "form": rec["form"][best],
        "accession": acc,
        "url": url,
        "accepted": rec.get("acceptanceDateTime", [None] * (best + 1))[best],
        "name": sub.get("name"),
    }


def template_defaults(template: str) -> dict[str, Any]:
    t = load("industry_templates")["templates"].get(template, {})
    return {
        "industry_template": template,
        "key_metrics": list(t.get("key_metrics_default", [])),
        "exposures": {
            "dimensions": {
                d: {"level": "unknown", "basis": "pending_review"} for d in t.get("exposure_dimensions", [])
            },
            "customers": [],
            "suppliers": [],
            "competitors": [],
            "regulators": [],
            "geographies": [],
            "relations": {},
        },
        "official_sources": dict(t.get("official_sources_default", {})),
    }


def draft(
    conn: Conn,
    transport: Transport,
    drafter: ProfileDrafter | None,
    cik: str,
    company_id: str,
    template: str,
    now: datetime,
    storage: LocalDocStorage | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"profile": template_defaults(template), "items": [], "drafted_at": now.isoformat()}
    doc = latest_annual_report(transport, cik)
    if doc is None:
        out["note"] = "no 10-K / 20-F in the SEC submissions: template defaults only"
        return out
    raw = transport.get(doc["url"])
    accepted = (
        parse_acceptance(doc["accepted"], load("evidence")["sec_edgar"]["acceptance_datetime_tz"])
        if doc["accepted"]
        else None
    )
    res = ingest(
        conn,
        RawDocument(
            source_id=load("evidence")["sec_edgar"]["source_id"],
            external_ref=doc["accession"],
            title=f"{doc['form']} {doc['name'] or company_id}",
            content=raw,
            content_type="text/html",
            received_at=now,
            canonical_url=doc["url"],
            locator=f"sec:{doc['accession']}",
            source_published_at=accepted,
            source_published_precision="s" if accepted else None,
            missing_reason=None if accepted else "acceptance_time_missing",
            subject_company_ids=(company_id,),
        ),
        now,
        storage,
    )
    out["source"] = {"form": doc["form"], "accession": doc["accession"], "doc_version_id": res.doc_version_id}
    if drafter is None:
        out["note"] = "LLM draft not run (paid calls need approval): the reviewer fills the profile"
        return out
    text = normalized_text(raw, "text/html")[: int(load("onboarding")["profile"]["max_doc_chars"])]
    d = drafter.draft_profile(text, res.doc_version_id)
    out["llm_call_id"], out["llm_status"] = d.call_id, d.status
    if d.status != "succeeded":
        out["note"] = f"LLM draft {d.status}: {'; '.join(d.problems)[:300]}"
        return out
    ex = out["profile"]["exposures"]
    plural = {
        "customer": "customers",
        "supplier": "suppliers",
        "competitor": "competitors",
        "regulator": "regulators",
        "geography": "geographies",
    }
    for it in d.items:
        entry = {"value": it.value, "quote": it.quote, "span": it.span, "doc_version_id": res.doc_version_id}
        out["items"].append({"field": it.field, **entry})
        if it.field == "key_metric":
            continue  # metric names stay the template's until the reviewer maps them (no free-text metrics)
        ex[plural[it.field]].append(entry)
    return out
