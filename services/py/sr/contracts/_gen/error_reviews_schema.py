# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Cause(StrEnum):
    news_missed = "news_missed"
    time_misaligned = "time_misaligned"
    benchmark_issue = "benchmark_issue"
    data_delay = "data_delay"
    wrong_attribution = "wrong_attribution"
    regime_shift = "regime_shift"
    true_surprise = "true_surprise"
    other = "other"


class FollowUp(StrEnum):
    none = "none"
    data_fix = "data_fix"
    extraction_fix = "extraction_fix"
    event_taxonomy = "event_taxonomy"
    llm_eval_sample = "llm_eval_sample"
    feature_candidate = "feature_candidate"
    calibration_review = "calibration_review"


class ErrorReviews(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    review_id: str = Field(..., pattern="^erv_")
    item_id: str
    cause: Cause
    follow_up: FollowUp
    note: str | None = None
    reviewer: str
    at: common_schema.Timestamp
