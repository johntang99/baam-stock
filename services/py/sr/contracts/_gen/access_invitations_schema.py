# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class AppRole(StrEnum):
    none = "none"
    viewer = "viewer"
    researcher = "researcher"
    reviewer = "reviewer"
    admin = "admin"


class AccessInvitations(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    invitation_id: str = Field(..., pattern="^inv_")
    email: str
    app_role: AppRole
    audience: common_schema.Audience
    invited_by: str
    note: str | None = None
    created_at: common_schema.Timestamp
    expires_at: common_schema.Timestamp
    accepted_at: common_schema.Timestamp | None = None
    accepted_user_id: str | None = None
    revoked_at: common_schema.Timestamp | None = None
    revoked_by: str | None = None
    revoke_reason: str | None = None
