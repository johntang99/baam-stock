# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class TradingPositions(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    position_snapshot_id: str = Field(..., pattern="^tps_")
    account_id: str
    security_id: str
    qty: float
    avg_price: float | None = None
    source: str = Field(..., pattern="^(internal|broker)$")
    as_of: common_schema.Timestamp
