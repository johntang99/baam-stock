# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Kind(StrEnum):
    mode = "mode"
    limits = "limits"


class TradingSoloSignoffRequests(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    request_id: str = Field(..., pattern="^ssr_")
    account_id: str
    kind: Kind
    payload: dict[str, Any]
    requested_by: str
    note: str = Field(..., min_length=1)
    requested_at: common_schema.Timestamp
