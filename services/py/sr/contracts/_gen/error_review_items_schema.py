# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Reason(StrEnum):
    outside_p80 = "outside_p80"
    confident_miss = "confident_miss"


class ErrorReviewItems(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    item_id: str = Field(..., pattern="^erq_")
    prediction_id: str
    security_id: str
    target_id: common_schema.TargetId
    session_date: common_schema.Date
    schedule_slot_id: str | None = None
    reason: Reason
    severity: float = Field(..., ge=0.0)
    detail: dict[str, Any]
    queue_version: str
    added_at: common_schema.Timestamp
