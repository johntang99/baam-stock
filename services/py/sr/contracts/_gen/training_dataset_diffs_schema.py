# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Counts(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    added: int = Field(..., ge=0)
    removed: int = Field(..., ge=0)
    corrected: int = Field(..., ge=0)
    filtered: int = Field(..., ge=0)
    unfiltered: int = Field(..., ge=0)
    unchanged: int = Field(..., ge=0)


class TrainingDatasetDiffs(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    diff_id: str = Field(..., pattern="^dsd_")
    base_dataset_version_id: str
    dataset_version_id: str
    counts: Counts
    by_reason: dict[str, Any]
    split_changes: dict[str, Any]
    samples: list[dict[str, Any]]
    created_at: common_schema.Timestamp
