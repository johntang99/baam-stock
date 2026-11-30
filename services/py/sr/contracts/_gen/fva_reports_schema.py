# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class FvaReports(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    report_id: str = Field(..., pattern="^fvr_")
    target_id: common_schema.TargetId
    as_of: common_schema.Timestamp
    config_version: str
    window_sessions: int = Field(..., ge=1)
    model_version_ids: list[str]
    groups: dict[str, Any]
    calibration_by_slot: list[dict[str, Any]]
    flags: list[dict[str, Any]]
    created_at: common_schema.Timestamp
