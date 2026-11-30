# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Mode(StrEnum):
    off = "off"
    alerts_7a = "alerts_7a"
    confirm_7b = "confirm_7b"
    auto_7c = "auto_7c"


class TradingModeChanges(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    mode_change_id: str = Field(..., pattern="^mc_")
    seq: int = Field(..., ge=1)
    account_id: str
    mode: Mode
    real_orders: bool
    requested_by: str
    approved_by: str
    signoff_ref: str
    note: str
    at: common_schema.Timestamp
