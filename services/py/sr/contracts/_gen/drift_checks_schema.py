# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Result(StrEnum):
    ok = "ok"
    drift = "drift"
    insufficient = "insufficient"


class DriftChecks(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    drift_check_id: str = Field(..., pattern="^dft_")
    target_id: common_schema.TargetId
    model_version_id: str
    as_of: common_schema.Timestamp
    config_version: str
    metric: str
    recent: dict[str, Any]
    reference: dict[str, Any]
    diff: float | None = None
    ci95: list[float] | None = None
    result: Result
    by_group: list[dict[str, Any]]
    alert_id: str | None = None
    recalibration_model_version_id: str | None = None
    created_at: common_schema.Timestamp
