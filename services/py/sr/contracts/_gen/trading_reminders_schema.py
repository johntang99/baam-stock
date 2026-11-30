# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class TradingReminders(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    reminder_id: str = Field(..., pattern="^rem_")
    account_id: str
    signal_id: str
    security_id: str
    payload: dict[str, Any]
    created_at: common_schema.Timestamp
