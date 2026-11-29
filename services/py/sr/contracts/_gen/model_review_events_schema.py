# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Action(StrEnum):
    enter_shadow = "enter_shadow"
    submit = "submit"
    approve = "approve"
    reject = "reject"
    rollback = "rollback"
    retire = "retire"


class FromStatus(StrEnum):
    candidate = "candidate"
    shadow = "shadow"
    pending_approval = "pending_approval"
    live = "live"
    retired = "retired"
    rejected = "rejected"
    rolled_back = "rolled_back"


class ToStatus(StrEnum):
    candidate = "candidate"
    shadow = "shadow"
    pending_approval = "pending_approval"
    live = "live"
    retired = "retired"
    rejected = "rejected"
    rolled_back = "rolled_back"


class ModelReviewEvents(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    review_event_id: str = Field(..., pattern="^mre_")
    model_version_id: str
    action: Action
    actor: str
    note: str | None = None
    evaluation_id: str | None = None
    deployment_id: str | None = None
    from_status: FromStatus
    to_status: ToStatus
    at: common_schema.Timestamp
