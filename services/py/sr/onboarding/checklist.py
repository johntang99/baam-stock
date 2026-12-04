"""Checklist and audit helpers (DC onboarding_requests.checklist, onboarding_audit; contract-0.7.5)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sr.config import load
from sr.db import Conn, jsonb
from sr.ids import new_id


def initial_checklist() -> list[dict[str, Any]]:
    return [
        {
            "item": c["item"],
            "label": c["label"],
            "stage": c["stage"],
            "status": "todo",
            "evidence": None,
            "detail": {},
        }
        for c in load("onboarding")["checklist"]
    ]


def items_for(stage: str) -> list[str]:
    return [c["item"] for c in load("onboarding")["checklist"] if c["stage"] == stage]


def get_item(checklist: list[dict[str, Any]], item: str) -> dict[str, Any]:
    return next(c for c in checklist if c["item"] == item)


def summary(detail: dict[str, Any]) -> str | None:
    """DC `evidence` is a short text; the structured basis goes in `detail` (contract-0.7.5 note)."""
    if detail.get("reasons"):
        return "; ".join(str(r) for r in detail["reasons"])[:500]
    if detail.get("reason"):
        return str(detail["reason"])[:500]
    keys = ("cik", "benchmark_version_id", "profile_version_id", "report_complete", "note")
    parts = [f"{k}={detail[k]}" for k in keys if detail.get(k) not in (None, "", [])]
    return ", ".join(parts)[:500] or None


def set_item(
    checklist: list[dict[str, Any]], item: str, status: str, detail: dict[str, Any] | None = None
) -> None:
    c = get_item(checklist, item)
    if c["status"] == "waived" and status == "failed":
        return  # an admin waiver stands until the item passes on its own
    c["status"] = status
    if detail is not None:
        c["detail"] = detail
        c["evidence"] = summary(detail)


def audit(
    conn: Conn,
    onboarding_id: str,
    action: str,
    actor: str,
    at: datetime,
    from_stage: str | None = None,
    to_stage: str | None = None,
    item: str | None = None,
    reason: str | None = None,
    detail: dict[str, Any] | None = None,
) -> str:
    aid = new_id("oaud")
    conn.execute(
        """insert into onboarding_audit (audit_id, onboarding_id, action, actor, at, from_stage, to_stage, item, reason, detail)
           values (%s, %s, %s::onboarding_audit_action, %s, %s, %s::onboarding_stage, %s::onboarding_stage, %s, %s, %s)""",
        (aid, onboarding_id, action, actor, at, from_stage, to_stage, item, reason, jsonb(detail or {})),
    )
    return aid
