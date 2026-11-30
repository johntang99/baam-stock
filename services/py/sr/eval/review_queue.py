"""Large-error review queue (MEMO E-6; MP §7.1 ⑤; DP 3.11; config/eval_fva.yaml review_queue; OQ-74).

Every run looks at the settled primary forecasts of the last `lookback_sessions` sessions and adds to
error_review_items (once per forecast, append-only):
- outside_p80: the actual fell outside the forecast's p10–p90 interval (direction) or above its p80 (move);
  severity = how far outside, in pp;
- confident_miss: a direction forecast whose top class had at least `confident_miss_top_p` and missed;
  severity = that probability.
The most severe `max_items_per_run` are added. A researcher then tags the cause (news missed, time misaligned,
benchmark problem, true surprise, …) with error_review_tag(); tags are append-only and audited. Reading only:
predictions, settlements and forecast_vs_actual never change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.fva import TARGET_OF
from sr.ids import new_id
from sr.timeguard import assert_not_after, ensure_utc


def cfg() -> dict[str, Any]:
    return dict(load("eval_fva")["review_queue"])


def window_start(as_of: datetime, sessions: int) -> Any:
    cal = get_calendar()
    d = cal.session_for_instant(ensure_utc(as_of, "as_of").to_pydatetime()).session_date
    for _ in range(sessions - 1):
        d = cal.previous_open_session(d).session_date
    return d


def candidates(conn: Conn, as_of: datetime) -> list[dict[str, Any]]:
    c = cfg()
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = [
        dict(r)
        for r in conn.execute(
            """select p.prediction_id, p.security_id, p.target_row_id, p.schedule_slot_id, p.probabilities,
                      p.predicted_class, p.interval, p.move_quantiles, s.outcome_class, s.hit, s.relative_return_pp,
                      s.abs_relative_move_pp, s.settled_at, sn.session_date, r.snapshot_id,
                      sn.explanation_summary, p.published_at
                 from predictions p join prediction_runs r using (run_id)
                 join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
                 join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                      and s.settled_at <= %(t)s and s.invalid_reason is null
                where p.is_primary and p.shadow_of_prediction_id is null and sn.session_date >= %(start)s
                  and not exists (select 1 from error_review_items i where i.prediction_id = p.prediction_id)""",
            {"t": t, "start": window_start(t, int(c["lookback_sessions"]))},
        ).fetchall()
    ]
    assert_not_after([r["settled_at"] for r in rows], as_of, "settlements")
    out = []
    for r in rows:
        target = TARGET_OF[r["target_row_id"]]
        flags: dict[str, Any] = {}
        if r["interval"] and r["relative_return_pp"] is not None:
            q = r["interval"]["quantiles"]
            y, lo, hi = float(r["relative_return_pp"]), float(q["p10"]), float(q["p90"])
            if not lo <= y <= hi:
                flags["outside_p80"] = round(lo - y if y < lo else y - hi, 6)
        if r["move_quantiles"] and r["abs_relative_move_pp"] is not None:
            y, hi = float(r["abs_relative_move_pp"]), float(r["move_quantiles"]["p80"])
            if y > hi:
                flags["outside_p80"] = round(y - hi, 6)
        if r["probabilities"] and r["hit"] is False:
            top = max(float(v) for v in r["probabilities"].values())
            if top >= float(c["confident_miss_top_p"]):
                flags["confident_miss"] = round(top, 6)
        if not flags:
            continue
        reason = "outside_p80" if "outside_p80" in flags else "confident_miss"
        out.append(
            {
                "prediction_id": r["prediction_id"],
                "security_id": r["security_id"],
                "target_id": target,
                "session_date": r["session_date"],
                "schedule_slot_id": r["schedule_slot_id"],
                "reason": reason,
                "severity": float(flags[reason]),
                "detail": {
                    "flags": flags,
                    "probabilities": r["probabilities"],
                    "predicted_class": r["predicted_class"],
                    "outcome_class": r["outcome_class"],
                    "relative_return_pp": None
                    if r["relative_return_pp"] is None
                    else float(r["relative_return_pp"]),
                    "abs_relative_move_pp": None
                    if r["abs_relative_move_pp"] is None
                    else float(r["abs_relative_move_pp"]),
                    "interval": r["interval"]["quantiles"] if r["interval"] else None,
                    "move_quantiles": r["move_quantiles"],
                    "snapshot_id": r["snapshot_id"],
                    "explanation_summary": r["explanation_summary"],
                    "published_at": r["published_at"].isoformat(),
                },
            }
        )
    return out


def build_queue(conn: Conn, as_of: datetime) -> list[str]:
    """Adds this run's items (most severe first, per reason, then by size); returns the new item ids."""
    c = cfg()
    found = candidates(conn, as_of)
    found.sort(key=lambda x: (x["reason"] != "outside_p80", -x["severity"], x["prediction_id"]))
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    ids = []
    for x in found[: int(c["max_items_per_run"])]:
        iid = new_id("erq")
        r = conn.execute(
            """insert into error_review_items (item_id, prediction_id, security_id, target_id, session_date,
                   schedule_slot_id, reason, severity, detail, queue_version, added_at)
               values (%s, %s, %s, %s::target_id, %s, %s, %s::review_queue_reason, %s, %s, %s, %s)
               on conflict (prediction_id) do nothing returning item_id""",
            (iid, x["prediction_id"], x["security_id"], x["target_id"], x["session_date"], x["schedule_slot_id"],
             x["reason"], x["severity"], jsonb(x["detail"]), c["version"], t),
        ).fetchone()  # fmt: skip
        if r is not None:
            ids.append(str(r["item_id"]))
    return ids


def tag(
    conn: Conn, item_id: str, cause: str, actor: str, follow_up: str = "none", note: str | None = None
) -> str:
    """Tag as `actor` (researcher) through the database function, as the page does."""
    from sr.train.deploy import _call

    return str(
        _call(
            conn,
            actor,
            "researcher",
            "select error_review_tag(%s, %s, %s, %s)",
            (item_id, cause, follow_up, note),
        )
    )
