"""Live schedule slots (DP 2.24; D-43; DC forecast_schedules.miss_rule; AC-54; OQ-69).

- Prewarm: the scheduler queues a `run_forecast` job with `prewarm: true` `prewarm_s` before each slot. Its handler
  builds the slot's run context ahead of time (models, history) and checks the slot can be served (a model for each
  target, fresh quotes); the slot job then only runs the pipeline. Slot jobs are claimed before other jobs due at
  the same time (queue order).
- On time: a slot is `on_time` when its forecasts (published or abstained for a non-timing reason) are published
  within the grace of the slot; `missed` when they were recorded as `abstained/slot_missed` (late, never reissued);
  `absent` when nothing was published by the time the grace ran out (worker down). `pending` until then.
- Alerts: `check_slots()` opens one alert per missed / absent security x slot x day (`slot_missed|sec|slot|date`).
  A miss is not recovered automatically: the alert stays open until someone acknowledges it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

import numpy as np

from sr.calendar.schedule import schedule_slots
from sr.config import load
from sr.db import Conn
from sr.ops.alerts import open_alert
from sr.ops.notify import Notifier
from sr.timeguard import ensure_utc

Outcome = Literal["on_time", "missed", "absent", "pending"]


@dataclass(frozen=True)
class SlotOutcome:
    security_id: str
    slot_id: str
    scheduled_for: datetime
    outcome: Outcome
    delay_s: float | None  # first publish time - slot time
    prediction_ids: tuple[str, ...]


def grace() -> timedelta:
    return timedelta(seconds=int(load("forecast_schedule")["miss_rule"]["grace_s"]))


def slot_outcomes(
    conn: Conn, session_date: date, security_ids: list[str], now: datetime
) -> list[SlotOutcome]:
    t = ensure_utc(now, "now").to_pydatetime()
    out = []
    for sl in schedule_slots(session_date):
        if sl.status != "scheduled" or not sl.target_ids or sl.scheduled_for > t:
            continue
        for sec in security_ids:
            rows = conn.execute(
                """select prediction_id, published_at, status, abstain_reason from predictions
                    where security_id = %s and schedule_slot_id = %s and scheduled_for = %s
                      and published_at <= %s order by published_at, prediction_id""",
                (sec, sl.slot_id, sl.scheduled_for, t),
            ).fetchall()
            ids = tuple(r["prediction_id"] for r in rows)
            delay = (rows[0]["published_at"] - sl.scheduled_for).total_seconds() if rows else None
            outcome: Outcome
            if any(r["abstain_reason"] == "slot_missed" for r in rows):
                outcome = "missed"
            elif rows and rows[0]["published_at"] <= sl.scheduled_for + grace():
                outcome = "on_time"
            elif t > sl.scheduled_for + grace():
                outcome = "absent" if not rows else "missed"
            else:
                outcome = "pending"
            out.append(SlotOutcome(sec, sl.slot_id, sl.scheduled_for, outcome, delay, ids))
    return out


def alert_ref(o: SlotOutcome) -> str:
    return f"slot_missed|{o.security_id}|{o.slot_id}|{ensure_utc(o.scheduled_for, 't').date().isoformat()}"


def check_slots(
    conn: Conn,
    session_date: date,
    security_ids: list[str],
    now: datetime,
    notifier: Notifier | None = None,
) -> list[SlotOutcome]:
    """Alert on every slot that was missed or never published once its grace (+ a margin) has passed.
    Returns the slots whose alert was opened by this call (an open alert is not duplicated)."""
    cfg = load("live")["slots"]
    t = ensure_utc(now, "now").to_pydatetime()
    margin = timedelta(seconds=int(cfg["alert_after_grace_s"]))
    flagged = []
    for o in slot_outcomes(conn, session_date, security_ids, t):
        if o.outcome in ("missed", "absent") and t >= o.scheduled_for + grace() + margin:
            what = (
                "Not published on time (recorded as slot_missed; not republished)"
                if o.outcome == "missed"
                else "Due but not published (no forecast record)"
            )
            _, made = open_alert(
                conn,
                cfg["alert"]["kind"],
                alert_ref(o),
                cfg["alert"]["severity"],
                f"{o.security_id} {o.slot_id} {what}",
                t,
                notifier,
            )
            if made:
                flagged.append(o)
    return flagged


def delay_p95_s(outcomes: list[SlotOutcome]) -> float | None:
    d = [o.delay_s for o in outcomes if o.delay_s is not None]
    return float(np.percentile(d, 95)) if d else None
