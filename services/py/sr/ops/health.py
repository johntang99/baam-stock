"""Source health checks (DP 2.11; DC data_source_health, §6.1 check_sources; AC-36; OQ-65).

`check_sources()` turns what the live process knows about each source (evidence poller state, md-ingest tick
times) into one `data_source_health` row per source and the matching alerts:
- no success for `down_after_s` (5 min) -> status `down`, warning alert (`source_down`; `quote_stale` for the
  market-data feed); for `critical_after_s` (15 min) -> a critical alert as well;
- slow polls or a high failure share -> `degraded` (+ `source_latency` warning when slow);
- answering again (healthy, or degraded while the last hour's failure share is still high) -> the outage
  alerts are resolved automatically; the latency alert closes when p95 is back under the limit.
`check_backlog()` raises `settlement_backlog` while settle_due jobs are overdue and resolves it when they are not.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from sr.config import load
from sr.db import Conn
from sr.ops.alerts import open_alert, resolve_alerts
from sr.ops.notify import Notifier
from sr.timeguard import ensure_utc


@dataclass
class SourceSignal:
    source_id: str
    last_success_at: datetime | None
    first_seen_at: datetime  # when monitoring started (outage clock when nothing ever succeeded)
    latencies_ms: list[float] = field(default_factory=list)
    attempts_1h: int = 0
    failures_1h: int = 0
    disabled: bool = False
    market_data: bool = False
    note: str | None = None


@dataclass
class _Window:
    events: deque[tuple[datetime, bool]] = field(default_factory=lambda: deque(maxlen=2000))


class PollerHealth:
    """Keeps the last hour of poll outcomes per source from LivePoller records."""

    def __init__(self, started_at: datetime) -> None:
        self.started_at = started_at
        self.win: dict[str, _Window] = {}

    def record(self, records: list[Any]) -> None:
        for r in records:
            if r.status in ("ok", "failed"):
                self.win.setdefault(r.source_id, _Window()).events.append((r.at, r.status == "ok"))

    def signals(self, poller: Any, now: datetime) -> list[SourceSignal]:
        out = []
        cut = now - timedelta(hours=1)
        for sid, st in poller.state.items():
            ev = [e for e in self.win.get(sid, _Window()).events if e[0] >= cut]
            out.append(
                SourceSignal(
                    sid,
                    st.last_success_at,
                    self.started_at,
                    list(st.latencies_ms),
                    len(ev),
                    sum(not ok for _, ok in ev),
                    st.disabled,
                    note=st.last_error,
                )
            )
        return out


def market_signal(ingest: Any, started_at: datetime) -> SourceSignal:
    """md-ingest: the newest tick received counts as the last success."""
    last = max(
        (lt.last_received_at for lt in ingest.lat.values() if lt.last_received_at is not None), default=None
    )
    lat = [x for lt in ingest.lat.values() for x in list(lt.samples)[-200:]]
    return SourceSignal(
        ingest.store.source_id,
        None if last is None else last.to_pydatetime(),
        started_at,
        lat,
        market_data=True,
    )


def assess(sig: SourceSignal, now: datetime) -> tuple[str, float]:
    cfg = load("ops")["health"]
    since = sig.last_success_at or sig.first_seen_at
    outage = max(0.0, (now - since).total_seconds())
    if sig.market_data:  # a tick feed is measured against the stale threshold, and only in regular hours
        from sr.calendar import get_calendar

        s = get_calendar().session_for_instant(now)
        if not (s.open_at and s.close_at and s.open_at <= now < s.close_at):
            return "healthy", 0.0
        since = max(since, s.open_at)  # the clock starts at the open, not overnight
        outage = max(0.0, (now - since).total_seconds())
        if outage >= float(cfg["down_after_s"]):
            return "down", outage
        return ("degraded" if outage >= float(cfg["quote_stale_after_s"]) else "healthy"), outage
    if outage >= float(cfg["down_after_s"]):
        return "down", outage
    p95 = float(np.percentile(sig.latencies_ms, 95)) if sig.latencies_ms else 0.0
    err = sig.failures_1h / sig.attempts_1h if sig.attempts_1h else 0.0
    if (
        outage >= float(cfg["degraded_after_s"])
        or p95 > float(cfg["latency_p95_max_ms"])
        or err > float(cfg["error_rate_degraded"])
    ):
        return "degraded", outage
    return "healthy", outage


def check_sources(
    conn: Conn, signals: list[SourceSignal], now: datetime, notifier: Notifier | None = None
) -> list[dict[str, Any]]:
    t = ensure_utc(now, "now").to_pydatetime()
    cfg = load("ops")["health"]
    meta = {
        r["source_id"]: r
        for r in conn.execute(
            "select source_id, license_scope, verification_status from data_sources"
        ).fetchall()
    }
    rows = []
    for sig in signals:
        if sig.disabled or sig.source_id not in meta:
            continue
        status, outage = assess(sig, t)
        lat = sig.latencies_ms
        row = {
            "source_id": sig.source_id,
            "checked_at": t,
            "status": status,
            "latency_p50_ms": float(np.percentile(lat, 50)) if lat else None,
            "latency_p95_ms": float(np.percentile(lat, 95)) if lat else None,
            "last_success_at": sig.last_success_at,
            "error_rate_1h": round(sig.failures_1h / sig.attempts_1h, 4) if sig.attempts_1h else None,
            "license_scope": meta[sig.source_id]["license_scope"],
            "verification_status": meta[sig.source_id]["verification_status"],
            "note": (sig.note or "")[:500] or None,
        }
        conn.execute(
            """insert into data_source_health (source_id, checked_at, status, latency_p50_ms, latency_p95_ms, last_success_at,
                   error_rate_1h, license_scope, verification_status, note)
               values (%(source_id)s, %(checked_at)s, %(status)s::health_status, %(latency_p50_ms)s, %(latency_p95_ms)s,
                   %(last_success_at)s, %(error_rate_1h)s, %(license_scope)s::license_scope,
                   %(verification_status)s::source_verification_status, %(note)s)
               on conflict (source_id, checked_at) do nothing""",
            row,
        )
        rows.append(row)
        kind = "quote_stale" if sig.market_data else "source_down"
        mins = int(outage // 60)
        if status == "down":
            open_alert(
                conn,
                kind,
                sig.source_id,
                "warning",
                f"{sig.source_id} has not succeeded for {mins} minutes",
                t,
                notifier,
            )
            if outage >= float(cfg["critical_after_s"]):
                open_alert(
                    conn,
                    kind,
                    sig.source_id,
                    "critical",
                    f"{sig.source_id} has been down for {mins} minutes (≥ 15 minutes)",
                    t,
                    notifier,
                )
        else:  # answering again: the outage alerts close (a degraded source may still be recovering)
            resolve_alerts(conn, kind, sig.source_id, t)
        p95 = row["latency_p95_ms"]
        if p95 is None or p95 <= float(cfg["latency_p95_max_ms"]):
            resolve_alerts(conn, "source_latency", sig.source_id, t)
        if p95 is not None and p95 > float(cfg["latency_p95_max_ms"]) and not sig.market_data:
            open_alert(
                conn,
                "source_latency",
                sig.source_id,
                "warning",
                f"{sig.source_id} p95 latency {p95:.0f} ms",
                t,
                notifier,
            )
    return rows


def check_backlog(conn: Conn, now: datetime, notifier: Notifier | None = None) -> int:
    t = ensure_utc(now, "now").to_pydatetime()
    cut = t - timedelta(seconds=float(load("ops")["backlog"]["settlement_overdue_s"]))
    n = int(
        conn.execute(
            """select count(*) as n from jobs where job_type = 'settle_due'
                  and status in ('queued', 'retry_wait', 'running', 'dead') and run_after < %s""",
            (cut,),
        ).fetchone()["n"]  # type: ignore[index]
    )
    if n:
        open_alert(
            conn, "settlement_backlog", "settle_due", "warning", f"{n} settlement jobs overdue", t, notifier
        )
    else:
        resolve_alerts(conn, "settlement_backlog", "settle_due", t)
    return n
