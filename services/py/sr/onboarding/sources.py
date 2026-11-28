"""Stage 3 · sources and peer basket (DP 2.10; MP §3 A row 3; D-08; OQ-64).

- Peer basket: for templates with a configured basket (semiconductor -> semis_peer_v1), a new benchmark
  `bm_<basket>_ex_<ticker>` with the target excluded and equal weights, effective from the next UTC day (DC §3.6:
  defined before first use; never back-dated). Templates without a basket fail the item (configure one first).
- Sources: SEC EDGAR by CIK and the template's policy sources are attached automatically; company IR feeds come
  from the reviewed profile (`official_sources.company_ir`), otherwise the item records that one is still missing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sr.config import load
from sr.db import Conn, jsonb


def basket(conn: Conn, security_id: str, template: str, now: datetime) -> tuple[str, dict[str, Any]]:
    """('done' | 'failed', evidence). Reuses an existing basket for the security."""
    name = load("onboarding")["baskets_by_template"].get(template)
    if not name:
        return "failed", {"reason": f"no peer basket configured for template {template!r}"}
    cfg = load("benchmarks")[name]
    key = security_id.removeprefix("sec_")
    bid = f"bm_{name.removesuffix('_v1')}_ex_{key}"
    have = conn.execute(
        "select benchmark_version_id, constituents from benchmark_versions where benchmark_id = %s order by version desc limit 1",
        (bid,),
    ).fetchone()
    if have is not None:
        return "done", {
            "benchmark_id": bid,
            "benchmark_version_id": have["benchmark_version_id"],
            "reused": True,
        }
    sec_of = {
        r["value"]: r["security_id"]
        for r in conn.execute(
            "select value, security_id from security_identifiers where id_type = 'ticker' and valid_to is null"
        ).fetchall()
    }
    members = [sec_of[t] for t in cfg["constituents"] if t in sec_of and sec_of[t] != security_id]
    missing = [t for t in cfg["constituents"] if t not in sec_of]
    if not members:
        return "failed", {"reason": "no basket constituents known", "missing": missing}
    w = 1.0 / len(members)
    eff = (now + timedelta(days=1)).date()
    bvid = f"bmv_{name.removesuffix('_v1')}_ex_{key}_v1"
    conn.execute(
        """insert into benchmark_definitions (benchmark_id, kind, target_security_id, methodology, missing_rule)
           values (%s, 'peer_basket', %s, %s, %s) on conflict do nothing""",
        (bid, security_id, cfg["methodology"], cfg["missing_rule"]),
    )
    conn.execute(
        """insert into benchmark_versions (benchmark_version_id, benchmark_id, version, effective_from, constituents,
               sync_tolerance_ms, defined_at) values (%s, %s, 1, %s, %s, %s, %s)""",
        (
            bvid,
            bid,
            eff,
            jsonb([{"security_id": m, "weight": w} for m in members]),
            int(cfg["sync_tolerance_ms"]),
            now,
        ),
    )
    conn.execute(
        "update securities set primary_benchmark_id = %s where security_id = %s and primary_benchmark_id is null",
        (bid, security_id),
    )
    return "done", {
        "benchmark_id": bid,
        "benchmark_version_id": bvid,
        "effective_from": eff.isoformat(),
        "constituents": members,
        "missing_constituents": missing,
    }


def sources(cik: str | None, profile: dict[str, Any] | None, template: str) -> tuple[str, dict[str, Any]]:
    tpl = load("industry_templates")["templates"].get(template, {})
    official = dict(tpl.get("official_sources_default", {}))
    ir = list(((profile or {}).get("official_sources") or {}).get("company_ir") or [])
    attached: list[dict[str, Any]] = []
    if cik:
        attached.append(
            {"source_id": "src_sec_edgar", "cik": cik, "forms": load("evidence")["sec_edgar"]["forms"]}
        )
    for p in official.get("policy", []):
        attached.append({"source_id": f"src_{p}" if p == "federal_register" else p, "kind": "policy"})
    for url in ir:
        attached.append({"source_id": "src_company_ir", "feed_url": url})
    pending = [] if ir else ["company_ir feed: add the IR RSS URL in the profile (reviewer)"]
    if not cik:
        return "failed", {"attached": attached, "reason": "no CIK: SEC filings cannot be attached"}
    return "done", {"attached": attached, "pending": pending, "licensed_news": "disabled until D-15"}
