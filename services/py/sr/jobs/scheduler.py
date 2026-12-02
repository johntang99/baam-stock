"""Live scheduler: turns the session calendar into queued jobs (DP 2.02, 2.24 core; D-17, D-43; OQ-58).

- `enqueue_session()`: for each security, one `build_snapshot` job per scheduled 5-minute / session-check trigger
  (D-17) and, optionally, one `run_forecast` job per sched-0.1 slot (D-43) plus its prewarm job `prewarm_s` earlier
  (DP 2.24, `sr.jobs.slots`). Keys are deterministic, so running the scheduler twice for a day queues nothing new.
- `enqueue_event_snapshot()` / `enqueue_move_snapshot()`: snapshot jobs from events and market-move rules.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sr.calendar import get_calendar
from sr.calendar.schedule import schedule_slots
from sr.config import load
from sr.db import Conn
from sr.jobs.queue import enqueue
from sr.snapshot.builder import schedule
from sr.snapshot.triggers import cooldown_bucket
from sr.timeguard import ensure_utc


def _iso(t: datetime) -> str:
    return ensure_utc(t, "t").isoformat()


def snapshot_payload(
    security_id: str, trigger_type: str, trigger_ref: str | None, as_of: datetime
) -> dict[str, Any]:
    return {
        "security_id": security_id,
        "trigger_type": trigger_type,
        "trigger_ref": trigger_ref,
        "as_of": _iso(as_of),
    }


def enqueue_session(
    conn: Conn, session_date: date, security_ids: list[str], slots: bool = True
) -> dict[str, int]:
    s = get_calendar().session(session_date)
    n = {"build_snapshot": 0, "run_forecast": 0, "prewarm": 0, "existing": 0}
    prewarm = timedelta(seconds=int(load("live")["slots"]["prewarm_s"]))
    for sec in security_ids:
        for t in schedule(s):
            _, made = enqueue(
                conn,
                "build_snapshot",
                snapshot_payload(sec, t.trigger_type, t.trigger_ref, t.analysis_as_of),
                f"snap|{sec}|{t.trigger_type}|{_iso(t.analysis_as_of)}",
                t.analysis_as_of,
            )
            n["build_snapshot" if made else "existing"] += 1
        if not slots:
            continue
        for sl in schedule_slots(session_date):
            if sl.status != "scheduled" or not sl.target_ids:
                continue
            payload = {
                "security_id": sec,
                "slot_id": sl.slot_id,
                "targets": list(sl.target_ids),
                "scheduled_for": _iso(sl.scheduled_for),
            }
            if prewarm > timedelta(0):
                _, made = enqueue(
                    conn,
                    "run_forecast",
                    {**payload, "prewarm": True},
                    f"prewarm|{sec}|{sl.slot_id}|{session_date.isoformat()}",
                    sl.scheduled_for - prewarm,
                )
                n["prewarm" if made else "existing"] += 1
            _, made = enqueue(
                conn,
                "run_forecast",
                payload,
                f"slot|{sec}|{sl.slot_id}|{session_date.isoformat()}",
                sl.scheduled_for,
            )
            n["run_forecast" if made else "existing"] += 1
    return n


def enqueue_shadow_score(conn: Conn, session_date: date) -> tuple[str, bool] | None:
    """DP 3.05: one shadow_score job per session, `after_close_min` after the close (the last windows have settled)."""
    s = get_calendar().session(session_date)
    if s.close_at is None:
        return None
    at = s.close_at + timedelta(minutes=int(load("jobs")["shadow_score"]["after_close_min"]))
    return enqueue(
        conn,
        "shadow_score",
        {"session_date": session_date.isoformat()},
        f"shadow_score|{session_date.isoformat()}",
        at,
    )


def enqueue_back_office(conn: Conn, session_date: date) -> list[tuple[str, bool]]:
    """DP 3.11-3.13 / 3.15: after the shadow scoring, one fva_daily job (review queue, drift checks, report) and one
    compliance_check job per session."""
    s = get_calendar().session(session_date)
    if s.close_at is None:
        return []
    out = []
    for job_type in ("fva_daily", "compliance_check"):
        at = s.close_at + timedelta(minutes=int(load("jobs")[job_type]["after_close_min"]))
        out.append(
            enqueue(
                conn,
                job_type,
                {"session_date": session_date.isoformat()},
                f"{job_type}|{session_date.isoformat()}",
                at,
            )  # fmt: skip
        )
    return out


def enqueue_horizon(conn: Conn, session_date: date, security_ids: list[str]) -> list[tuple[str, bool]]:
    """DP 5.08: the 16:30 horizon slot and the day's horizon settlement — ONLY when config/horizon.yaml `enabled` is
    true (default false; a person turns it on, nothing here does)."""
    if not load("horizon")["enabled"]:
        return []
    s = get_calendar().session(session_date)
    if s.close_at is None:
        return []
    out = []
    for sec in security_ids:
        at = s.close_at + timedelta(minutes=int(load("jobs")["horizon_publish"]["after_close_min"]))
        out.append(enqueue(conn, "horizon_publish", {"security_id": sec, "session_date": session_date.isoformat()},
                           f"horizon_publish|{sec}|{session_date.isoformat()}", at))  # fmt: skip
    at = s.close_at + timedelta(minutes=int(load("jobs")["horizon_settle"]["after_close_min"]))
    out.append(enqueue(conn, "horizon_settle", {"session_date": session_date.isoformat()},
                       f"horizon_settle|{session_date.isoformat()}", at))  # fmt: skip
    return out


def enqueue_daily(conn: Conn, session_date: date) -> list[tuple[str, bool]]:
    """OQ-88: the daily shadow line on free data. Data jobs (fundamentals, daily bars, filings calendar) always; the
    16:30 horizon forecasts and their settlement only through enqueue_horizon (horizon.enabled, a person's switch)."""
    s = get_calendar().session(session_date)
    if s.close_at is None:
        return []
    c = load("jobs")["daily_data"]
    day = session_date.isoformat()
    out = []
    for job_type, payload in (
        ("fundamentals_sync", {"session_date": day, "security_ids": list(c["forecast_securities"])}),
        ("bars_daily", {"session_date": day, "symbols": list(c["bar_symbols"])}),
        ("filings_sync", {"session_date": day}),
    ):
        at = s.close_at + timedelta(minutes=int(c[job_type]["after_close_min"]))
        out.append(enqueue(conn, job_type, payload, f"{job_type}|{day}", at))
    return out + enqueue_horizon(conn, session_date, list(c["forecast_securities"]))


def enqueue_signal_paper(conn: Conn, session_date: date) -> list[tuple[str, bool]]:
    """DP 6.06: one paper-book job per definition in paper trading — ONLY when config/signals.yaml `paper_enabled` is
    true (default false; a person turns it on, nothing here does)."""
    if not load("signals")["paper_enabled"]:
        return []
    s = get_calendar().session(session_date)
    if s.close_at is None:
        return []
    at = s.close_at + timedelta(minutes=int(load("jobs")["signal_paper"]["after_close_min"]))
    out = []
    for r in conn.execute(
        "select signal_definition_id from signal_definitions where status in ('paper', 'pending_approval', 'approved') order by 1"
    ).fetchall():
        d = r["signal_definition_id"]
        out.append(enqueue(conn, "signal_paper", {"signal_definition_id": d, "session_date": session_date.isoformat()},
                           f"signal_paper|{d}|{session_date.isoformat()}", at))  # fmt: skip
    return out


def enqueue_event_snapshot(conn: Conn, security_id: str, event_id: str, as_of: datetime) -> tuple[str, bool]:
    t = ensure_utc(as_of, "as_of").floor("1s").to_pydatetime()
    return enqueue(
        conn,
        "build_snapshot",
        snapshot_payload(security_id, "event", event_id, t),
        f"snap|{security_id}|event|{event_id}|{_iso(t)}",
        t,
    )


def enqueue_move_snapshot(conn: Conn, security_id: str, rule_id: str, as_of: datetime) -> tuple[str, bool]:
    t = ensure_utc(as_of, "as_of").floor("1s").to_pydatetime()
    return enqueue(
        conn,
        "build_snapshot",
        snapshot_payload(security_id, "market_move", rule_id, t),
        f"snap|{security_id}|move|{rule_id}|{cooldown_bucket(t)}",
        t,
    )
