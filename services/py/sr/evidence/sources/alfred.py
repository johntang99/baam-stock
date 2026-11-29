"""ALFRED vintage source (DP 2.19; D-15; DC macro_releases).

ALFRED returns one observation per (reference date, real-time period): `realtime_start` is the vintage date on
which that value was published, `date` the reference period. Every vintage becomes its own macro_releases row.
Live calls need FRED_API_KEY (read from the environment, never stored); archive mode reads a captured JSON body.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from typing import Any

from sr.config import load
from sr.evidence.sources.transport import Transport


@dataclass(frozen=True)
class Vintage:
    series_id: str
    reference_period: str  # 2026-10 for monthly series
    vintage_date: date
    value: float


class AlfredSource:
    def __init__(self, transport: Transport, archive: bool = True) -> None:
        self.cfg: dict[str, Any] = load("macro")
        self.source_id: str = self.cfg["source_id"]
        self.transport = transport
        self.archive = archive

    def url(self, series_id: str, start: date, end: date) -> str:
        if self.archive:
            return str(self.cfg["archive_url"]).format(series_id=series_id)
        key = os.environ.get(self.cfg["api_key_env"], "").strip()
        if not key:
            raise RuntimeError(f"set {self.cfg['api_key_env']} for live ALFRED calls")
        return str(self.cfg["observations_url"]).format(
            series_id=series_id, start=start.isoformat(), end=end.isoformat(), api_key=key
        )

    def vintages(self, series_id: str, start: date, end: date) -> list[Vintage]:
        """All vintages published in [start, end] (by vintage date). Missing values ('.') are skipped."""
        if series_id not in self.cfg["series"]:
            raise KeyError(f"series {series_id} not configured in config/macro.yaml")
        body = json.loads(self.transport.get(self.url(series_id, start, end)))
        out = []
        for o in body.get("observations", []):
            if o.get("value") in (None, ".", ""):
                continue
            vd = date.fromisoformat(o["realtime_start"])
            if not start <= vd <= end:
                continue
            out.append(Vintage(series_id, o["date"][:7], vd, float(o["value"])))
        return sorted(out, key=lambda v: (v.reference_period, v.vintage_date))
