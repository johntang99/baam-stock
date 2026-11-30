# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, RootModel

from . import common_schema


class Volume(RootModel[int]):
    root: int = Field(..., ge=0)


class DailyBars(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    security_id: str
    session_date: common_schema.Date
    bar_version: int = Field(..., ge=1)
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float = Field(..., gt=0.0)
    official_close_ts: common_schema.Timestamp
    volume: Volume | None = None
    split_ratio: float = Field(..., gt=0.0)
    dividend_cash: float = Field(..., ge=0.0)
    source_id: str
    received_at: common_schema.Timestamp
    available_at: common_schema.Timestamp
