"""Stage 5 · data validation against D-35 (DP 2.10; AC-32; OQ-64).

Each checklist item of the stage gets done / failed with the numbers that decided it. Any failure blocks the
onboarding with all reasons listed; an admin may waive an item (written to onboarding_audit) or the company is
downgraded to `peer_only` / given more data.
"""

from __future__ import annotations

from typing import Any

from sr.config import load
from sr.db import Conn
from sr.features.llm_gate import PromptNotApproved, require_approved


def _below(v: float | None, minimum: float) -> bool:
    return v is None or float(v) < float(minimum)


def check(conn: Conn, report: dict[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    g = load("onboarding")["gates"]
    out: dict[str, tuple[str, dict[str, Any]]] = {}

    hist = []
    if _below(report.get("years"), g["minute_years_min"]):
        hist.append(f"minute data {report.get('years')} years < {g['minute_years_min']} years")
    if _below(report.get("second_years"), g["second_years_min"]):
        hist.append(f"second data {report.get('second_years')} years < {g['second_years_min']} years")
    if _below(report.get("coverage_pct"), g["coverage_pct_min"]):
        hist.append(f"coverage {report.get('coverage_pct')}% < {g['coverage_pct_min']}%")
    out["backfill_quotes"] = ("failed" if hist else "done", {"reasons": hist, "gates": "D-35"})

    qq = []
    if _below(report.get("qualifying_quote_pct"), g["qualifying_quote_pct_min"]):
        qq.append(
            f"qualifying-quote rate {report.get('qualifying_quote_pct')}% < {g['qualifying_quote_pct_min']}%"
        )
    if _below(report.get("sync_success_pct"), g["sync_success_pct_min"]):
        qq.append(f"sync success rate {report.get('sync_success_pct')}% < {g['sync_success_pct_min']}%")
    out["quote_quality"] = ("failed" if qq else "done", {"reasons": qq})

    n = report.get("news_time_known_pct")
    out["news_time"] = (
        (
            "failed",
            {
                "reasons": [
                    f"news with known time precision {n}% < {g['news_time_known_pct_min']}%"
                    if n is not None
                    else "no news to audit"
                ]
            },
        )
        if _below(n, g["news_time_known_pct_min"])
        else ("done", {"reasons": []})
    )

    llm = load("llm")
    provider = llm["provider"]
    model = "fake-extractor-0.1" if provider == "fake" else llm["anthropic"]["model"]
    try:
        require_approved(conn, provider, model, llm["prompts"]["extract_facts"])
        out["llm_spotcheck"] = ("done", {"reasons": [], "prompt_version": llm["prompts"]["extract_facts"]})
    except PromptNotApproved as e:
        out["llm_spotcheck"] = ("failed", {"reasons": [f"LLM extraction failed D-32: {e}"]})
    return out


def reasons(results: dict[str, tuple[str, dict[str, Any]]], checklist: list[dict[str, Any]]) -> list[str]:
    waived = {c["item"] for c in checklist if c["status"] == "waived"}
    return [
        r
        for item, (st, ev) in results.items()
        if st == "failed" and item not in waived
        for r in ev["reasons"]
    ]
