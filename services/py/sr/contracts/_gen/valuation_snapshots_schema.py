# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class ValuationSnapshots(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    valuation_id: str = Field(..., pattern="^val_")
    security_id: str
    metric: str = Field(..., pattern="^[a-z0-9_]+$")
    value: float
    as_of_date: common_schema.Date
    source_id: str
    received_at: common_schema.Timestamp
    available_at: common_schema.Timestamp
