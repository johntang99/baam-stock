# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Status(StrEnum):
    pass_ = "pass"
    findings = "findings"


class ComplianceRuns(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    compliance_run_id: str = Field(..., pattern="^cpl_")
    as_of: common_schema.Timestamp
    config_version: str
    status: Status
    checks: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    alert_id: str | None = None
    created_at: common_schema.Timestamp
