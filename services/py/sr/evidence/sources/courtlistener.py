"""CourtListener / RECAP docket source (DP 2.20; D-15; DC docket_entries).

Returns the raw docket entries of one docket. Live calls need COURTLISTENER_API_TOKEN (environment only); archive
mode reads a captured JSON body. A transport failure is raised to the caller, which records the outage
(source_down), never "no new entries" (AC-47).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sr.config import load
from sr.evidence.sources.transport import Transport


@dataclass(frozen=True)
class RawDocketEntry:
    entry_no: int
    date_filed: date
    entered_at: datetime | None
    description: str
    body: dict[str, Any]


class CourtListenerSource:
    def __init__(self, transport: Transport, archive: bool = True) -> None:
        self.cfg: dict[str, Any] = load("dockets")
        self.source_id: str = self.cfg["source_id"]
        self.transport = transport
        self.archive = archive

    def url(self, docket_id: str) -> str:
        if self.archive:
            return str(self.cfg["archive_url"]).format(docket_id=docket_id)
        if not os.environ.get(self.cfg["token_env"], "").strip():
            raise RuntimeError(f"set {self.cfg['token_env']} for live CourtListener calls")
        return str(self.cfg["entries_url"]).format(docket_id=docket_id)

    def entries(self, docket_id: str) -> list[RawDocketEntry]:
        body = json.loads(self.transport.get(self.url(docket_id)))
        out = []
        for r in body.get("results", []):
            if r.get("entry_number") is None:
                continue  # unnumbered minute entries have no stable identity
            ent = r.get("date_entered") or None
            out.append(
                RawDocketEntry(
                    int(r["entry_number"]),
                    date.fromisoformat(r["date_filed"]),
                    datetime.fromisoformat(ent.replace("Z", "+00:00")) if ent else None,
                    str(r.get("description") or "").strip(),
                    r,
                )
            )
        return sorted(out, key=lambda e: e.entry_no)
