# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Status(StrEnum):
    completed = "completed"
    failed = "failed"


class GateResult(StrEnum):
    pass_ = "pass"
    fail = "fail"
    inconclusive = "inconclusive"


class BacktestRuns(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    backtest_run_id: str = Field(..., pattern="^bt_")
    signal_definition_id: str
    cost_model_version: str
    data_range: dict[str, Any]
    folds: list[dict[str, Any]]
    config_hash: str
    code_version: str
    status: Status
    metrics: dict[str, Any]
    gate_config_version: str
    gate_result: GateResult
    failed_conditions: list[str]
    created_at: common_schema.Timestamp
    idempotency_key: str
