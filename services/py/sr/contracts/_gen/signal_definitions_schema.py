# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Status(StrEnum):
    draft = "draft"
    backtested = "backtested"
    paper = "paper"
    pending_approval = "pending_approval"
    approved = "approved"
    rejected = "rejected"
    retired = "retired"


class SignalDefinitions(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    signal_definition_id: str = Field(..., pattern="^sigdef_")
    name: str = Field(..., pattern="^[a-z0-9_]+$")
    version: int = Field(..., ge=1)
    rules: dict[str, Any]
    input_targets: list[common_schema.TargetId]
    input_model_version_ids: list[str]
    cost_model_version: str
    gate_config_version: str
    status: Status
    created_by: str
    created_at: common_schema.Timestamp
    supersedes_definition_id: str | None = None
