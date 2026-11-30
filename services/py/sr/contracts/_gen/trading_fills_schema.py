# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class TradingFills(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    fill_id: str = Field(..., pattern="^tfl_")
    order_id: str
    broker_fill_id: str
    qty: float = Field(..., gt=0.0)
    price: float = Field(..., gt=0.0)
    fee: float = Field(..., ge=0.0)
    filled_at: common_schema.Timestamp
    received_at: common_schema.Timestamp
