# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, RootModel

from . import common_schema


class Action(StrEnum):
    enter = "enter"
    exit = "exit"
    no_entry = "no_entry"


class Direction(StrEnum):
    long = "long"
    short = "short"


class SizePct(RootModel[float]):
    root: float = Field(..., ge=0.0, le=100.0)


class MaxHoldSessions(RootModel[int]):
    root: int = Field(..., ge=1)


class State(StrEnum):
    open = "open"
    filled = "filled"
    expired = "expired"
    cancelled = "cancelled"


class Signals(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    signal_id: str = Field(..., pattern="^sig_")
    signal_definition_id: str
    security_id: str
    session_date: common_schema.Date
    generated_at: common_schema.Timestamp
    action: Action
    direction: Direction | None = None
    size_pct: SizePct | None = None
    stop_rel_pp: float | None = None
    take_rel_pp: float | None = None
    max_hold_sessions: MaxHoldSessions | None = None
    prediction_ids: list[str]
    reasons: dict[str, Any]
    state: State
    idempotency_key: str
