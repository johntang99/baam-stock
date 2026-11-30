# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Decision(StrEnum):
    confirm = "confirm"
    reject = "reject"


class TradingTradeApprovals(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    approval_id: str = Field(..., pattern="^tap_")
    order_id: str
    decision: Decision
    decided_by: str
    note: str | None = None
    at: common_schema.Timestamp
