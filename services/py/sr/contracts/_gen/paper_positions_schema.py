# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, RootModel

from . import common_schema


class Direction(StrEnum):
    long = "long"
    short = "short"


class Status(StrEnum):
    open = "open"
    closed = "closed"


class ExitPrice(RootModel[float]):
    root: float = Field(..., gt=0.0)


class PaperPositions(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    paper_position_id: str = Field(..., pattern="^pp_")
    signal_definition_id: str
    signal_id: str
    security_id: str
    direction: Direction
    weight: float = Field(..., gt=0.0)
    entry_session: common_schema.Date
    entry_price: float = Field(..., gt=0.0)
    hedged: bool
    status: Status
    exit_session: common_schema.Date | None = None
    exit_price: ExitPrice | None = None
    exit_reason: str | None = None
    net_ret_pp: float | None = None
