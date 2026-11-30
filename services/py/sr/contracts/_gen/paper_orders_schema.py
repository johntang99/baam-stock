# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Side(StrEnum):
    buy = "buy"
    sell = "sell"


class Status(StrEnum):
    open = "open"
    filled = "filled"
    cancelled = "cancelled"
    rejected = "rejected"


class PaperOrders(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    paper_order_id: str = Field(..., pattern="^po_")
    signal_id: str
    security_id: str
    side: Side
    order_type: str = Field(..., pattern="^moc$")
    weight: float = Field(..., gt=0.0)
    session_date: common_schema.Date
    created_at: common_schema.Timestamp
    status: Status
    reason: str
    idempotency_key: str
