"""Alpaca's free news API as an evidence source (OQ-96). Not the licensed newswire of D-15.

On the free data plan the feed is fiscal.ai: headline and summary (no article body), tickers tagged, real time,
history from 2026-04-29. Only items tagged with a covered ticker are kept, linked to those companies.

Point in time: `source_published_at` is the vendor's `created_at` (seconds). `received_at` is when *this system*
first fetched the item. A backfilled item therefore only becomes visible from its fetch time, never at its
vendor time. A vendor edit (`updated_at` moves, text changes) arrives as a correction version of the same
document (external_ref = the vendor id).

Off unless `config/live_evidence.yaml alpaca_news.enabled` is true or its env switch is "1".
"""

from __future__ import annotations

import os
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from sr.config import load
from sr.evidence.sources.base import RawDocument
from sr.marketdata.providers.alpaca import Http, http_from_env
from sr.timeguard import ensure_utc

NEWS_URL = "https://data.alpaca.markets/v1beta1/news"


def cfg() -> dict[str, Any]:
    return dict(load("live_evidence")["alpaca_news"])


def enabled() -> bool:
    c = cfg()
    return bool(c["enabled"]) or os.environ.get(str(c["enabled_env"]), "") == "1"


def _utc(v: str) -> datetime:
    return pd.Timestamp(v).tz_convert("UTC").to_pydatetime(warn=False)


def company_of(ticker: str) -> str:
    return f"co_{ticker.lower()}"


class AlpacaNewsSource:
    def __init__(
        self,
        symbols: list[str] | None = None,
        http: Http | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        c = cfg()
        self.source_id: str = str(c["source_id"])
        self.symbols = [s.upper() for s in (symbols or c["symbols"])]
        self._http, self.clock = http, clock
        self.page_limit, self.max_pages = int(c["page_limit"]), int(c["max_pages"])

    @property
    def http(self) -> Http:
        if self._http is None:
            self._http = http_from_env()
        return self._http

    def items(self, symbols: list[str], start: datetime, end: datetime | None = None) -> list[dict[str, Any]]:
        """Raw vendor items with created_at in [start, end], oldest first (paged)."""
        q: dict[str, Any] = {
            "symbols": ",".join(symbols),
            "start": ensure_utc(start, "start").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": self.page_limit,
            "sort": "asc",
        }
        if end is not None:
            q["end"] = ensure_utc(end, "end").strftime("%Y-%m-%dT%H:%M:%SZ")
        out: list[dict[str, Any]] = []
        for _ in range(self.max_pages):
            d = self.http(f"{NEWS_URL}?{urllib.parse.urlencode(q)}")
            out += list(d.get("news") or [])
            tok = d.get("next_page_token")
            if not tok:
                break
            q["page_token"] = tok
        return out

    def to_document(self, n: dict[str, Any], received_at: datetime) -> RawDocument | None:
        tagged = [str(s).upper() for s in n.get("symbols") or []]
        mine = [s for s in self.symbols if s in tagged]
        if not mine:
            return None
        head = str(n.get("headline") or "").strip()
        summary = str(n.get("summary") or "").strip()
        body = str(n.get("content") or "").strip()
        text = "\n\n".join(x for x in (head, summary, body) if x)
        return RawDocument(
            source_id=self.source_id,
            external_ref=f"alpaca_news:{n['id']}",
            title=head[:500],
            content=text.encode(),
            content_type="text/html" if body else "text/plain",
            received_at=received_at,
            arrival_mode="live",
            canonical_url=n.get("url") or None,
            locator=f"alpaca_news:{n['id']}:{n.get('source', '')}",
            source_published_at=_utc(str(n["created_at"])),
            source_published_precision="s",
            subject_company_ids=tuple(company_of(s) for s in mine),
        )

    def poll(self, since_utc: datetime) -> list[RawDocument]:
        if not enabled():
            raise RuntimeError(
                "Alpaca news is off (live_evidence.yaml alpaca_news.enabled or its env switch)"
            )
        since = ensure_utc(since_utc, "since_utc").to_pydatetime()
        now = ensure_utc(self.clock(), "clock").to_pydatetime()
        docs = []
        for n in self.items(self.symbols, since, now):
            d = self.to_document(n, now)
            if d is not None:
                docs.append(d)
        return docs

    def headlines(self, ticker: str, at: datetime, lookback_min: int) -> list[dict[str, Any]]:
        """Headlines tagged `ticker` created in (at - lookback, at], newest first. Never an item after `at`."""
        t = ensure_utc(at, "at").to_pydatetime()
        start = t - pd.Timedelta(minutes=lookback_min)
        got = [n for n in self.items([ticker.upper()], start, t) if _utc(str(n["created_at"])) <= t]
        got.sort(key=lambda n: str(n["created_at"]), reverse=True)
        return [{"created_at": n["created_at"], "headline": n.get("headline", "")} for n in got]


def backfill_titles(conn: Any, storage: Any = None) -> int:
    """contract-1.7: rows of news sources ingested before the `title` column get the first line of their stored
    text (the headline). The guard allows this once per row (title null -> set). Returns rows filled."""
    from sr.evidence.storage import LocalDocStorage

    st = storage or LocalDocStorage()
    rows = conn.execute(
        """select v.doc_version_id, v.storage_path from source_document_versions v
            join source_documents d using (doc_id) join data_sources ds on ds.source_id = d.source_id
           where ds.kind = 'news' and v.title is null and v.storage_path is not null"""
    ).fetchall()
    n = 0
    for r in rows:
        head = st.get(r["storage_path"]).decode("utf-8", "replace").split("\n", 1)[0].strip()[:500]
        if head:
            conn.execute(
                "update source_document_versions set title = %s where doc_version_id = %s and title is null",
                (head, r["doc_version_id"]),
            )
            n += 1
    return n
