# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class FundamentalSnapshots(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    fundamental_id: str = Field(..., pattern="^fun_")
    security_id: str
    metric: str = Field(..., pattern="^[a-z0-9_]+$")
    fiscal_period: str
    period_end: common_schema.Date
    value: float
    unit: str
    form: str | None = None
    accession: str | None = None
    source_id: str
    filed_at: common_schema.Timestamp
    available_at: common_schema.Timestamp
    restates_fundamental_id: str | None = None
