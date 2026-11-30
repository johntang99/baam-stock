# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Action(StrEnum):
    grant = "grant"
    change = "change"
    revoke = "revoke"


class AppRole(StrEnum):
    none = "none"
    viewer = "viewer"
    researcher = "researcher"
    reviewer = "reviewer"
    admin = "admin"


class AccessGrants(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    grant_id: str = Field(..., pattern="^agr_")
    seq: int = Field(..., ge=1)
    user_id: str
    action: Action
    app_role: AppRole
    audience: common_schema.Audience
    invitation_id: str | None = None
    actor: str
    reason: str | None = None
    at: common_schema.Timestamp
