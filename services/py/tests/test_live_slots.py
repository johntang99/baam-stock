"""DP 2.24 live schedule slots (AC-54; D-43, D-44; OQ-69): prewarm, on-time publishing, slot_missed + alert, and the
forecast-vs-actual rows / accuracy rollups written as forecasts publish and settle. The feed is the SYNTHETIC fixture
(虚构) replayed as live ticks."""

from datetime import datetime, time, timedelta

from sr.calendar.calendar import et_to_utc
from sr.jobs.live_day import run_live_day
from sr.jobs.queue import claim, enqueue
from sr.jobs.scheduler import enqueue_session
from sr.jobs.slots import check_slots, slot_outcomes
from tests.test_live_day import DAY, PILOT, history_before, setup

SLOTS = ["s0830_pre_open", "s1000", "s1130", "s1300", "s1430", "s1630_next"]


def contexts(conn, tmp_path):  # type: ignore[no-untyped-def]
    import pandas as pd

    from sr.pipeline.orchestrator import RunContext
    from tests.test_forecast import models

    base = history_before(DAY)  # SYNTHETIC realised windows, copied for every pilot (sigma inputs)
    m, h = models(conn, tmp_path), pd.concat([base.assign(security_id=s) for s in PILOT], ignore_index=True)
    box: dict = {}  # type: ignore[type-arg]

    def run_context(at: datetime, lag: timedelta) -> RunContext:
        return RunContext(box["store"], m, h, prev_close=box["closes"], feature_dir=tmp_path, publish_lag=lag)

    def start(clock, store) -> None:  # type: ignore[no-untyped-def]
        box["store"], box["clock"] = store, clock

    return box, run_context, start


def test_scheduler_queues_prewarm_before_each_slot(conn) -> None:  # type: ignore[no-untyped-def]
    n = enqueue_session(conn, DAY, ["sec_nvda"])
    assert n["run_forecast"] == 6 and n["prewarm"] == 6
    assert enqueue_session(conn, DAY, ["sec_nvda"])["existing"] == n["build_snapshot"] + 12  # idempotent
    pre = conn.execute(
        """select run_after from jobs where job_type = 'run_forecast' and payload ->> 'slot_id' = 's1000'
            order by run_after"""
    ).fetchall()
    assert [r["run_after"] for r in pre] == [et_to_utc(DAY, time(9, 58)), et_to_utc(DAY, time(10, 0))]


def test_slot_forecast_is_claimed_before_other_jobs_due_at_the_same_time(conn) -> None:  # type: ignore[no-untyped-def]
    t = et_to_utc(DAY, time(10, 0))
    enqueue(conn, "build_snapshot", {"n": 1}, "a-snap", t)
    enqueue(conn, "run_forecast", {"n": 2}, "z-slot", t)
    assert claim(conn, "w", t)[0].job_type == "run_forecast"


def test_absent_slot_alerts_once(conn) -> None:  # type: ignore[no-untyped-def]
    """Worker down: nothing published for 10:00 -> `absent` after the grace, one alert (not repeated)."""
    at = et_to_utc(DAY, time(10, 2))
    assert {o.outcome for o in slot_outcomes(conn, DAY, ["sec_nvda"], at) if o.slot_id == "s1000"} == {
        "pending"
    }
    late = et_to_utc(DAY, time(10, 3, 30))
    flagged = check_slots(conn, DAY, ["sec_nvda"], late)
    assert [(o.slot_id, o.outcome) for o in flagged] == [("s0830_pre_open", "absent"), ("s1000", "absent")]
    assert check_slots(conn, DAY, ["sec_nvda"], late + timedelta(minutes=1)) == []
    refs = {r["ref"] for r in conn.execute("select ref from alerts where resolved_at is null")}
    assert "slot_missed|sec_nvda|s1000|2026-12-01" in refs


def test_ac54_late_slot_is_slot_missed_and_alerts(conn, raw_quotes, tmp_path) -> None:  # type: ignore[no-untyped-def]
    feed, symbols, closes = setup(raw_quotes)
    box, run_context, start = contexts(conn, tmp_path)
    box["closes"] = closes

    def slow_1000(handlers, clock):  # type: ignore[no-untyped-def]
        real = handlers["run_forecast"]

        def h(c, job, now):  # type: ignore[no-untyped-def]
            if job.payload["slot_id"] == "s1000" and not job.payload.get("prewarm"):
                clock.set(clock() + timedelta(seconds=200))  # the worker is stuck for 200 s
            return real(c, job, now)

        return {**handlers, "run_forecast": h}

    r = run_live_day(
        conn, feed, symbols, DAY, ["sec_nvda"], closes, run_context=run_context, slots=True,
        scan_every_s=300, until=et_to_utc(DAY, time(10, 8)), on_start=start, wrap_handlers=slow_1000,
    )  # fmt: skip
    got = {o.slot_id: o for o in r.slots}
    assert (
        got["s1000"].outcome == "missed" and got["s1000"].delay_s is not None and got["s1000"].delay_s > 180
    )
    rows = conn.execute(
        "select status, abstain_reason from predictions where schedule_slot_id = 's1000'"
    ).fetchall()
    assert len(rows) == 2 and {(p["status"], p["abstain_reason"]) for p in rows} == {
        ("abstained", "slot_missed")
    }
    assert [(o.slot_id, o.outcome) for o in r.slot_alerts] == [("s1000", "missed")]
    al = conn.execute(
        "select kind, severity from alerts where ref = 'slot_missed|sec_nvda|s1000|2026-12-01'"
    ).fetchall()
    assert [(a["kind"], a["severity"]) for a in al] == [("pipeline_failed", "warning")]
    # never reissued: the re-run of the scheduler queues nothing for 10:00
    assert enqueue_session(conn, DAY, ["sec_nvda"])["run_forecast"] == 0


def test_ac54_1000_forecast_settled_and_scored_by_1130(conn, raw_quotes, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """By 11:36 the 10:00 forecast is settled, its forecast-vs-actual row is complete and today's rollup
    counts it — what the stock page card shows (DP 2.25). AMD: the fixture widens NVDA's spread at 11:00:00-11:01:59
    on purpose, so NVDA's 10:00 forecast is unsettleable (no_sync_end_quote) by design."""
    feed, symbols, closes = setup(raw_quotes)
    box, run_context, start = contexts(conn, tmp_path)
    box["closes"] = closes
    r = run_live_day(
        conn, feed, symbols, DAY, ["sec_amd"], closes, run_context=run_context, slots=True,
        scan_every_s=300, until=et_to_utc(DAY, time(11, 36)), on_start=start,
    )  # fmt: skip
    got = {o.slot_id: o for o in r.slots}
    assert got["s1000"].outcome == got["s1130"].outcome == "on_time"
    p = conn.execute(
        """select prediction_id, status from predictions where schedule_slot_id = 's1000'
            and target_row_id = 'tgt_regular_60m_v1'"""
    ).fetchone()
    assert p["status"] == "settled"
    s = conn.execute(
        "select relative_return_pp, hit from prediction_settlements where prediction_id = %s and is_reporting_version",
        (p["prediction_id"],),
    ).fetchone()
    f = conn.execute(
        "select * from forecast_vs_actual where prediction_id = %s", (p["prediction_id"],)
    ).fetchone()
    assert f["status"] == "settled" and f["hit"] == s["hit"]
    assert abs(f["actual_path"][-1]["relative_pp"] - float(s["relative_return_pp"])) < 1e-9
    assert f["forecast_path"]["points"][-1]["min"] == 60
    cur = conn.execute(
        """select f.status from forecast_vs_actual f join predictions p using (prediction_id)
            where p.schedule_slot_id = 's1130' and p.target_row_id = 'tgt_regular_60m_v1'"""
    ).fetchone()
    assert cur is not None and cur["status"] == "published"  # the current forecast's row (11:35 snapshot)
    roll = conn.execute(
        """select n_published, n_settled from forecast_accuracy_rollups where security_id = 'sec_amd'
            and target_id = 'regular_60m' and group_key = 'all' and "window" = 'session'"""
    ).fetchone()
    assert roll["n_settled"] == 1 and roll["n_published"] >= 1  # rollups move on at settlement


def test_ac54_full_day_four_securities_on_time(conn, raw_quotes, tmp_path) -> None:  # type: ignore[no-untyped-def]
    feed, symbols, closes = setup(raw_quotes)
    box, run_context, start = contexts(conn, tmp_path)
    box["closes"] = closes
    r = run_live_day(
        conn, feed, symbols, DAY, PILOT, closes, run_context=run_context, slots=True,
        scan_every_s=300, on_start=start,
    )  # fmt: skip
    assert len(r.slots) == 4 * 6
    assert {(o.security_id, o.slot_id) for o in r.slots} == {(s, x) for s in PILOT for x in SLOTS}
    assert all(o.outcome == "on_time" for o in r.slots), [o for o in r.slots if o.outcome != "on_time"]
    assert r.slot_delay_p95_s is not None and r.slot_delay_p95_s <= 90
    assert r.slot_alerts == []
    n = conn.execute(
        "select count(*) n from predictions where sampling_rule = 'schedule_slot' and is_primary"
    ).fetchone()["n"]
    assert n == 4 * (1 + 2 + 2 + 2 + 3 + 1)  # one row per slot target (D-43)
