# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class PaperFills(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    paper_fill_id: str = Field(..., pattern="^pf_")
    paper_order_id: str
    fill_ts: common_schema.Timestamp
    price: float = Field(..., gt=0.0)
    weight: float = Field(..., gt=0.0)
    cost_bp: float = Field(..., ge=0.0)
    modeled_cost_bp: float = Field(..., ge=0.0)
    reference_quote_id: str | None = None
