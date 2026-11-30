# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Direction(StrEnum):
    long = "long"
    short = "short"


class BacktestTrades(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    backtest_run_id: str
    seq: int = Field(..., ge=0)
    security_id: str
    direction: Direction
    entry_session: common_schema.Date
    exit_session: common_schema.Date
    weight: float = Field(..., gt=0.0)
    gross_ret_pp: float
    basket_ret_pp: float | None = None
    cost_pp: float = Field(..., ge=0.0)
    net_ret_pp: float
    exit_reason: str
    model_ref: str
