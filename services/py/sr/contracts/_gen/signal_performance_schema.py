# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Mode(StrEnum):
    backtest = "backtest"
    paper = "paper"


class SignalPerformance(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    signal_definition_id: str
    mode: Mode
    session_date: common_schema.Date
    ref_id: str
    daily_net_return: float
    equity: float
    drawdown: float = Field(..., le=0.0)
    n_open: int = Field(..., ge=0)
    turnover: float = Field(..., ge=0.0)
    deviation: dict[str, Any] | None = None
    computed_at: common_schema.Timestamp
