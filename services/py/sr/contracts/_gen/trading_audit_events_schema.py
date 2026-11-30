# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class TradingAuditEvents(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    audit_id: str = Field(..., pattern="^tae_")
    seq: int = Field(..., ge=1)
    account_id: str | None = None
    actor: str
    action: str = Field(..., pattern="^[a-z0-9_]+$")
    object_type: str
    object_id: str
    detail: dict[str, Any]
    at: common_schema.Timestamp
    prev_hash: str
    hash: str
