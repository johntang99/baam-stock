# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class ObjectType(StrEnum):
    model_version = "model_version"
    signal_definition = "signal_definition"


class SoloReviews(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    solo_review_id: str = Field(..., pattern="^srv_")
    object_type: ObjectType
    object_id: str
    actor: str
    submitted_at: common_schema.Timestamp
    approved_at: common_schema.Timestamp
    note: str = Field(..., min_length=1)
