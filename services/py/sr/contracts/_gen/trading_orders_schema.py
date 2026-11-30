# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Side(StrEnum):
    buy = "buy"
    sell = "sell"


class Mode(StrEnum):
    off = "off"
    alerts_7a = "alerts_7a"
    confirm_7b = "confirm_7b"
    auto_7c = "auto_7c"


class Status(StrEnum):
    pending_confirmation = "pending_confirmation"
    rejected_by_person = "rejected_by_person"
    risk_rejected = "risk_rejected"
    submitted = "submitted"
    filled = "filled"
    cancelled = "cancelled"
    broker_rejected = "broker_rejected"
    expired = "expired"


class TradingOrders(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    order_id: str = Field(..., pattern="^ord_")
    account_id: str
    signal_id: str
    security_id: str
    symbol: str
    side: Side
    qty: float = Field(..., gt=0.0)
    order_type: str = Field(..., pattern="^moc$")
    notional_est: float = Field(..., ge=0.0)
    session_date: common_schema.Date
    mode: Mode
    real_order: bool
    status: Status
    risk_check: dict[str, Any]
    broker_order_id: str | None = None
    client_order_id: str
    reason: str
    created_at: common_schema.Timestamp
    updated_at: common_schema.Timestamp
