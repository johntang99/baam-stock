# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Status(StrEnum):
    match = "match"
    mismatch = "mismatch"


class TradingReconciliations(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    recon_id: str = Field(..., pattern="^rc_")
    account_id: str
    session_date: common_schema.Date
    status: Status
    diffs: dict[str, Any]
    at: common_schema.Timestamp
