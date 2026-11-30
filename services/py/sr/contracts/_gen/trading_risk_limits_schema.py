# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class TradingRiskLimits(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    risk_limits_id: str = Field(..., pattern="^rl_")
    account_id: str
    version: int = Field(..., ge=1)
    limits: dict[str, Any]
    signed_by_researcher: str
    signed_by_reviewer: str
    signoff_ref: str
    note: str
    effective_at: common_schema.Timestamp
