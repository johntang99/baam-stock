# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class AuditLog(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    audit_id: str = Field(..., pattern="^alog_")
    actor: str
    action: str = Field(..., pattern="^[a-z_]+$")
    object_type: str
    object_id: str
    at: common_schema.Timestamp
    detail: dict[str, Any]
