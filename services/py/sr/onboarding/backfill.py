"""Stage 4 · backfill and its report (DP 2.10; MP §3 A row 4; DC backfill_report; D-35; OQ-64).

`backfill_report()` measures what history the market-data provider holds for the security:
- years: span of minute bars; coverage_pct: bars / regular-session minutes in that span (XNYS calendar);
- qualifying_quote_pct / sync_success_pct: on the latest `sample_sessions` sessions of the 1-second layer,
  the share of seconds with a qualifying quote (qr-0.1) and the share of those with a synchronised basket (D-06);
- news_time_known_pct: share of the company's news documents (filings excluded: SEC gives exact acceptance
  times) whose publication time is known to the hour or better (`day` / `unknown` / missing do not count).
The D-13 vendor adapter supplies the real history; until then the provider is synthetic and the report says so.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Protocol

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn
from sr.events.reaction import sync_points
from sr.marketdata.quote_rules import evaluate_quotes


class HistoryProvider(Protocol):
    synthetic: bool

    def minute_bar_times(self, security_id: str, start: datetime, end: datetime) -> pd.DatetimeIndex: ...

    def second_history_start(self, security_id: str) -> datetime | None: ...

    def quotes_1s(self, ids: list[str], start: datetime, end: datetime) -> pd.DataFrame: ...


def _expected_minutes(first: datetime, last: datetime) -> int:
    cal = get_calendar()
    n = 0
    for s in cal.open_sessions(first.date(), last.date()):
        if s.open_at and s.close_at:
            n += int((s.close_at - s.open_at).total_seconds() // 60)
    return n


def news_time_known_pct(conn: Conn, company_id: str, as_of: datetime) -> tuple[float | None, int]:
    r = conn.execute(
        """select count(*) as n,
                  count(*) filter (where v.source_published_precision in ('ms', 's', 'minute', 'hour')) as known
             from source_document_versions v join source_documents d using (doc_id)
             join data_sources ds on ds.source_id = d.source_id
            where %s = any(d.subject_company_ids) and v.available_at <= %s
              and ds.kind not in ('filing', 'insider_filing')""",
        (company_id, as_of),
    ).fetchone()
    assert r is not None
    n = int(r["n"])
    return (round(100.0 * int(r["known"]) / n, 2) if n else None), n


def backfill_report(
    conn: Conn,
    provider: HistoryProvider,
    security_id: str,
    company_id: str,
    basket: list[str],
    now: datetime,
) -> dict[str, Any]:
    cfg = load("onboarding")
    span_start = now - timedelta(days=int(365.25 * float(cfg["gates"]["minute_years_min"])) + 30)
    bars = provider.minute_bar_times(security_id, span_start, now)
    years = coverage = None
    if len(bars):
        first, last = bars.min().to_pydatetime(), bars.max().to_pydatetime()
        years = round((last - first).days / 365.25, 3)
        exp = _expected_minutes(first, last)
        coverage = round(100.0 * len(bars) / exp, 2) if exp else None
    s0 = provider.second_history_start(security_id)
    second_years = round((now - s0).days / 365.25, 3) if s0 else None

    cal = get_calendar()
    sessions = [
        s
        for s in cal.open_sessions((now - timedelta(days=40)).date(), now.date())
        if s.close_at and s.close_at <= now
    ]
    sample = sessions[-int(cfg["backfill"]["sample_sessions"]) :]
    n_rows = n_qual = n_sync = 0
    for s in sample:
        assert s.open_at is not None and s.close_at is not None
        q = provider.quotes_1s([security_id, *basket], s.open_at, s.close_at)
        if q.empty:
            continue
        ev = evaluate_quotes(q)
        mine = ev[ev["security_id"] == security_id]
        n_rows += len(mine)
        n_qual += int(mine["is_qualifying"].sum())
        n_sync += len(sync_points(ev, security_id, basket, pd.Timestamp(s.open_at), pd.Timestamp(s.close_at)))
    news, n_docs = news_time_known_pct(conn, company_id, now)
    return {
        "years": years,
        "coverage_pct": coverage,
        "qualifying_quote_pct": round(100.0 * n_qual / n_rows, 2) if n_rows else None,
        "sync_success_pct": round(100.0 * n_sync / n_qual, 2) if n_qual else None,
        "news_time_known_pct": news,
        # supporting detail (not gates by themselves)
        "second_years": second_years,
        "sample_sessions": [s.session_date.isoformat() for s in sample],
        "news_docs": n_docs,
        "synthetic": bool(getattr(provider, "synthetic", True)),
        "computed_at": now.isoformat(),
    }


REPORT_FIELDS = ("years", "coverage_pct", "qualifying_quote_pct", "sync_success_pct", "news_time_known_pct")
