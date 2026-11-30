# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Action(StrEnum):
    trigger = "trigger"
    resume = "resume"


class Source(StrEnum):
    manual = "manual"
    daily_loss = "daily_loss"
    consecutive_rejects = "consecutive_rejects"
    broker_disconnect = "broker_disconnect"
    reconciliation_mismatch = "reconciliation_mismatch"
    drill = "drill"


class TradingKillSwitchEvents(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    event_id: str = Field(..., pattern="^ks_")
    seq: int = Field(..., ge=1)
    account_id: str
    action: Action
    source: Source
    reason: str
    actor: str
    flatten: bool
    detail: dict[str, Any]
    at: common_schema.Timestamp
