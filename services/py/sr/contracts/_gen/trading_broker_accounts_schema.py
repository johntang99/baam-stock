# AUTO-GENERATED from packages/contracts/schemas by scripts/gen-py.sh. Do not edit.

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from . import common_schema


class Kind(StrEnum):
    paper = "paper"
    real = "real"


class TradingBrokerAccounts(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_schema.SchemaVersion | None = None
    account_id: str = Field(..., pattern="^acct_")
    broker: str
    kind: Kind
    label: str
    base_currency: str
    credentials_ref: str | None = None
    created_by: str
    created_at: common_schema.Timestamp
