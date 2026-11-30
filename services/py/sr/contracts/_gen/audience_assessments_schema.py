# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class AudienceAssessments(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    assessment_id: str = Field(..., pattern="^aas_")
    model_version_id: str
    target_id: common_schema.TargetId
    config_version: str
    eligible_audience: common_schema.Audience
    passing_slices: list[str]
    slice_results: list[dict[str, Any]]
    failed_conditions: list[str]
    metrics: dict[str, Any]
    as_of: common_schema.Timestamp
    created_at: common_schema.Timestamp
