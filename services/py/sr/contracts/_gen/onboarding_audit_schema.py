# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Action(StrEnum):
    created = "created"
    stage_advanced = "stage_advanced"
    blocked = "blocked"
    unblocked = "unblocked"
    item_status = "item_status"
    item_waived = "item_waived"
    profile_drafted = "profile_drafted"
    profile_approved = "profile_approved"
    rejected = "rejected"


class FromStage(StrEnum):
    draft = "draft"
    profile_review = "profile_review"
    sources_configured = "sources_configured"
    backfilling = "backfilling"
    data_validated = "data_validated"
    training = "training"
    shadow = "shadow"
    active = "active"
    blocked = "blocked"
    rejected = "rejected"
    paused = "paused"


class ToStage(StrEnum):
    draft = "draft"
    profile_review = "profile_review"
    sources_configured = "sources_configured"
    backfilling = "backfilling"
    data_validated = "data_validated"
    training = "training"
    shadow = "shadow"
    active = "active"
    blocked = "blocked"
    rejected = "rejected"
    paused = "paused"


class OnboardingAudit(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    audit_id: str = Field(..., pattern="^oaud_")
    onboarding_id: str = Field(..., pattern="^onb_")
    action: Action
    actor: str
    at: common_schema.Timestamp
    from_stage: FromStage | None = None
    to_stage: ToStage | None = None
    item: str | None = None
    reason: str | None = None
    detail: dict[str, Any]
