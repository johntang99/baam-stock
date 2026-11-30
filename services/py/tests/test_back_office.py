"""DP 3.11 / 3.12 / 3.15 back office: large-error review queue, drift checks and rolling recalibration, grouped
forecast-vs-actual report (AC-55; MP §7.1; MEMO E-6; OQ-74). SYNTHETIC data (虚构): 80 sessions of two slots
whose 10:00 forecasts turn overconfident over the last 20 sessions."""

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import psycopg
import pytest
from psycopg.types.json import Jsonb

from sr.calendar import get_calendar
from sr.calendar.calendar import et_to_utc
from sr.eval.drift import check_drift
from sr.eval.metrics import CLASSES, brier
from sr.eval.residuals import build_report
from sr.eval.review_queue import build_queue, tag
from sr.forecast.run import load_models
from sr.ids import new_id
from sr.pipeline.orchestrator import run_pipeline
from sr.train.recalibrate import Recalibrated, fit_post, recalibrate, settled_rows
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import DAY, NVDA, SLOT
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx
from tests.test_training_admin import settle_all

SLOTS = {"s1000": time(10, 0), "s1300": time(13, 0)}
SECS = (NVDA, "sec_amd")  # two securities: 40 rows per slot in the recent 20 sessions (groups need >= 30)
N_DAYS, RECENT = 80, 20


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=55))


def sessions(n: int, before: date) -> list[date]:
    cal, out, d = get_calendar(), [], before
    for _ in range(n):
        d = cal.previous_open_session(d).session_date
        out.append(d)
    return sorted(out)


def probs_for(top: float, k: int) -> dict[str, float]:
    rest = (1 - top) / 2
    return {c: (top if i == k else rest) for i, c in enumerate(CLASSES)}


def scenario(day_ix: int, slot: str) -> tuple[dict[str, float], str]:
    """Calibrated (top 0.5, hit 50 %) everywhere except s1000 in the last RECENT sessions (top 0.8, hit 30 %)."""
    over = slot == "s1000" and day_ix >= N_DAYS - RECENT
    top, hit = (0.8, (day_ix % 10) < 3) if over else (0.5, ((day_ix + (slot == "s1300")) % 10) < 5)
    k = day_ix % 3
    outcome = CLASSES[k] if hit else CLASSES[(k + 1) % 3]
    return probs_for(top, k), outcome


def _insert(conn, table: str, row: dict) -> None:  # type: ignore[no-untyped-def,type-arg]
    js = {x["column_name"] for x in conn.execute(
        "select column_name from information_schema.columns where table_name = %s and data_type = 'jsonb'", (table,)).fetchall()}  # fmt: skip
    conn.execute(f"insert into {table} ({', '.join(row)}) values ({', '.join(['%s'] * len(row))})",
                 [Jsonb(v) if k in js and v is not None else v for k, v in row.items()])  # fmt: skip


def synth_line(conn, provider, tmp_path) -> dict:  # type: ignore[no-untyped-def,type-arg]
    """One real settled forecast (the template: snapshot, run, model, settlement), cloned onto N_DAYS sessions before
    DAY x two schedule slots as PRIMARY slot forecasts with scenario() probabilities and outcomes."""
    c = ctx(conn, provider, tmp_path)
    res = run_pipeline(conn, [NVDA], ["regular_60m"], "replay", SLOT, c)
    pid = res.outputs["prediction_ids"][0]
    settle_all(conn, provider, [pid])
    p = dict(conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone())
    r = dict(conn.execute("select * from prediction_runs where run_id = %s", (p["run_id"],)).fetchone())
    sn = dict(
        conn.execute(
            "select * from security_state_snapshots where snapshot_id = %s", (r["snapshot_id"],)
        ).fetchone()
    )
    st = dict(conn.execute("select * from prediction_settlements where prediction_id = %s and is_reporting_version",
                           (pid,)).fetchone())  # fmt: skip
    days = sessions(N_DAYS, DAY)
    ids = []
    for i, d in enumerate(days):
        for (slot, at), sec in ((x, y) for x in SLOTS.items() for y in SECS):
            delta = et_to_utc(d, at) - SLOT

            def shift(row: dict, delta: timedelta = delta, d: date = d) -> dict:  # type: ignore[type-arg]
                return {k: (v + delta if isinstance(v, datetime) else d if isinstance(v, date) else v)
                        for k, v in row.items()}  # fmt: skip

            probs, outcome = scenario(i, slot)
            tag_ = f"{d}|{slot}|{sec}"
            s2 = shift(sn) | {
                "snapshot_id": new_id("snap"),
                "dedupe_key": f"{sn['dedupe_key']}|{tag_}",
                "security_id": sec,
            }
            r2 = shift(r) | {"run_id": new_id("run"), "snapshot_id": s2["snapshot_id"],
                             "idempotency_key": f"{r['idempotency_key']}|{tag_}"}  # fmt: skip
            p2 = shift(p) | {"prediction_id": new_id("pred"), "run_id": r2["run_id"], "probabilities": probs, "security_id": sec,
                             "predicted_class": max(probs, key=lambda k: probs[k]), "is_primary": True,
                             "sampling_rule": "schedule_slot", "schedule_slot_id": slot, "schedule_version": "sched-0.1",
                             "scheduled_for": et_to_utc(d, at), "display_tier": "validated_public"}  # fmt: skip
            st2 = shift(st) | {"settlement_id": new_id("stl"), "prediction_id": p2["prediction_id"],
                               "outcome_class": outcome, "hit": outcome == p2["predicted_class"],
                               "brier": brier(probs, outcome)}  # fmt: skip
            for table, row in (("security_state_snapshots", s2), ("prediction_runs", r2), ("predictions", p2),
                               ("prediction_settlements", st2)):  # fmt: skip
                _insert(conn, table, row)
            ids.append(p2["prediction_id"])
    return {"model": r["model_version_id"], "ids": ids, "days": days, "ctx": c}


def frozen(conn) -> str:  # type: ignore[no-untyped-def]
    rows = conn.execute(
        "select to_jsonb(p) p, (select jsonb_agg(to_jsonb(s) order by s.settlement_id) from prediction_settlements s "
        "where s.prediction_id = p.prediction_id) s from predictions p order by p.prediction_id"
    ).fetchall()
    return hashlib.sha256(
        json.dumps([[r["p"], r["s"]] for r in rows], sort_keys=True, default=str).encode()
    ).hexdigest()


def after(days: list[date]) -> datetime:
    return datetime.combine(days[-1], time(23, 0), tzinfo=UTC)


@pytest.fixture
def line(conn, provider, tmp_path):  # type: ignore[no-untyped-def]
    return synth_line(conn, provider, tmp_path)


def test_ac55_report_highlights_the_overconfident_slot(conn, line) -> None:  # type: ignore[no-untyped-def]
    rid, rep = build_report(conn, "regular_60m", after(line["days"]))
    slots = {g["key"]: g for g in rep["groups"]["slot"]}
    assert slots["s1000"]["n_settled"] == 120 and slots["s1300"]["n_settled"] == 120  # the 60-session window
    assert "residual_bias" in slots["s1000"]["flags"] and "calibration_gap" in slots["s1000"]["flags"]
    assert slots["s1000"]["residual"] > 0 and slots["s1000"]["residual_ci95"][0] > 0  # confidence > accuracy
    assert slots["s1300"]["flags"] == [] and abs(slots["s1300"]["residual"]) < 1e-9
    cal = {c["slot"]: c for c in rep["calibration_by_slot"]}
    bins = {b["p_low"]: b for b in cal["s1000"]["bins"]}
    assert bins[0.8]["mean_forecast"] == 0.8 and bins[0.8]["observed"] == pytest.approx(0.3)  # the deviation
    assert cal["s1000"]["gap"] > 0.1 and cal["s1300"]["gap"] == pytest.approx(0.0, abs=1e-9)
    assert {(f["dim"], f["key"]) for f in rep["flags"]} == {("slot", "s1000")}
    secs = {g["key"]: g for g in rep["groups"]["security"]}
    assert (
        set(secs) == set(SECS)
        and secs[NVDA]["n_settled"] == 120
        and secs[NVDA]["bss_class_frequency"] is not None
    )
    row = conn.execute("select * from fva_reports where report_id = %s", (rid,)).fetchone()
    assert row["config_version"] == "fvr-0.1" and row["model_version_ids"] == [line["model"]]
    # small groups: counts only, never flagged
    _, early = build_report(conn, "regular_60m", datetime.combine(line["days"][9], time(23, 0), tzinfo=UTC))
    s = {g["key"]: g for g in early["groups"]["slot"]}["s1000"]
    assert s["n_settled"] == 20 and s["enough"] is False and s["flags"] == [] and s["brier"] is None


def test_ac55_drift_alerts_and_recalibration_only_enters_shadow(conn, line, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dep = new_id("dep")
    conn.execute(
        """insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note,
               effective_at, audience, state)
           values (%s, 'regular_60m', '{}', %s, 'u_rev', 'SYNTHETIC: the live model', now(), 'internal', 'active')""",
        (dep, line["model"]),
    )
    conn.execute("update model_versions set status = 'live' where model_version_id = %s", (line["model"],))
    before = frozen(conn)
    # before the 10:00 forecasts turned: no drift
    ok = check_drift(conn, "regular_60m", after(line["days"][: N_DAYS - RECENT]), out_dir=tmp_path)
    assert ok.result == "ok" and ok.recalibration_model_version_id is None
    d = check_drift(conn, "regular_60m", after(line["days"]), out_dir=tmp_path)
    assert d.result == "drift" and d.diff > 0 and d.ci95[0] > 0  # recent 20 sessions worse, CI excludes 0
    groups = {(g["dim"], g["key"]): g for g in d.by_group}
    assert groups[("slot", "s1000")]["flagged"] and not groups[("slot", "s1300")]["flagged"]
    a = conn.execute("select * from alerts where alert_id = %s", (d.alert_id,)).fetchone()
    assert a["kind"] == "drift" and a["resolved_at"] is None and "s1000" in a["message"]
    # the refit calibration is a NEW model version in shadow; the live deployment and model stay as they were
    rid = d.recalibration_model_version_id
    m = conn.execute("select * from model_versions where model_version_id = %s", (rid,)).fetchone()
    base = conn.execute(
        "select * from model_versions where model_version_id = %s", (line["model"],)
    ).fetchone()
    assert m["status"] == "shadow" and m["calibration_version"].startswith("recal_")
    assert m["calibration_version"] != base["calibration_version"] and base["status"] == "live"
    assert m["hyperparams"]["recalibration"]["base_model_version_id"] == line["model"]
    assert m["hyperparams"]["recalibration"]["groups"] == {"*": 240, "s1000": 120, "s1300": 120}
    live = conn.execute(
        "select deployment_id, to_model_version_id from model_deployments where state = 'active'"
    ).fetchall()
    assert [dict(x) for x in live] == [{"deployment_id": dep, "to_model_version_id": line["model"]}]
    tr = conn.execute("select t.* from training_runs t join model_versions v using (training_run_id) "
                      "where v.model_version_id = %s", (rid,)).fetchone()  # fmt: skip
    assert (
        tr["trigger"] == "drift"
        and tr["parent_model_version_id"] == line["model"]
        and tr["status"] == "completed"
    )
    # the candidate loads (its artifact names the base) and pulls the overconfident slot back
    lm = load_models(conn, rid, line["ctx"].models.move_id)
    assert isinstance(lm.direction, Recalibrated) and lm.calibration_version == m["calibration_version"]
    x = np.asarray([[0.8, 0.1, 0.1]])
    assert lm.direction.post["s1000"].transform(x)[0, 0] < 0.6
    assert lm.direction.post["s1300"].transform(np.asarray([[0.5, 0.25, 0.25]]))[0, 0] == pytest.approx(
        0.5, abs=0.05
    )
    # a second check opens no second candidate and no second alert
    d2 = check_drift(conn, "regular_60m", after(line["days"]), out_dir=tmp_path)
    assert d2.recalibration_model_version_id == rid and d2.alert_id == d.alert_id
    # published forecasts and settlements unchanged; drift checks are append-only
    assert frozen(conn) == before
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update drift_checks set result = 'ok' where drift_check_id = %s", (d.drift_check_id,))


def test_recalibration_reads_nothing_after_as_of(conn, line, tmp_path) -> None:  # type: ignore[no-untyped-def]
    cut = after(line["days"][:25])
    rows = settled_rows(conn, line["model"], cut, 60)
    assert rows and max(r["settled_at"] for r in rows) <= cut and len(rows) == 100
    assert {r["session_date"] for r in rows} <= set(line["days"][:25])
    post, groups = fit_post(
        rows, {"isotonic_min_rows": 300, "group_by": "schedule_slot_id", "group_min_rows": 60}
    )
    assert groups == {"*": 100} and set(post) == {"*"}  # 50 rows per slot < 60: pooled only
    r = recalibrate(conn, line["model"], datetime.combine(line["days"][5], time(23, 0), tzinfo=UTC), tmp_path)
    assert r.status == "insufficient" and r.model_version_id is None  # 24 rows < 60


def test_review_queue_and_tags(conn, line) -> None:  # type: ignore[no-untyped-def]
    at = after(line["days"])
    items = build_queue(conn, at)
    q = conn.execute("select * from error_review_items order by severity desc").fetchall()
    assert len(items) == len(q) > 0
    misses = [
        x for x in q if "confident_miss" in x["detail"]["flags"]
    ]  # (outside_p80 wins as the reason when both)
    assert misses and all(x["schedule_slot_id"] == "s1000" and x["detail"]["flags"]["confident_miss"] == 0.8
                          for x in misses)  # fmt: skip
    assert all(
        x["reason"] == ("outside_p80" if "outside_p80" in x["detail"]["flags"] else "confident_miss")
        for x in q
    )
    assert {x["session_date"] for x in q} <= set(line["days"][-5:])  # the last 5 sessions only
    assert misses[0]["detail"]["snapshot_id"] and misses[0]["detail"]["explanation_summary"] is not None
    assert build_queue(conn, at) == []  # once per forecast
    item = misses[0]["item_id"]
    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        _tag_as(conn, item, "viewer")
    with pytest.raises(psycopg.errors.Error, match="check constraint"):
        tag(conn, item, "other", "u_res")  # "other" needs a note
    rid = tag(
        conn, item, "regime_shift", "u_res", "calibration_review", "10:00 opening volatility (SYNTHETIC)"
    )
    tag(conn, item, "time_misaligned", "u_res2", "data_fix", "second look")
    with as_user(conn, "u_res", "researcher"):
        v = conn.execute("select * from error_review_queue where item_id = %s", (item,)).fetchone()
    assert v["cause"] == "time_misaligned" and v["n_reviews"] == 2 and v["reviewer"] == "u_res2"
    with as_user(conn, "v1", "viewer", "selected_v3"):
        assert conn.execute("select count(*) n from error_review_queue").fetchone()["n"] == 0
    log = conn.execute("select * from audit_log where action = 'error_review_tagged' order by at").fetchall()
    assert [x["detail"]["review_id"] for x in log][0] == rid and log[0]["actor"] == "u_res"


def _tag_as(conn, item: str, role: str) -> None:  # type: ignore[no-untyped-def]
    with as_user(conn, "v1", role, "selected_v3"):
        conn.execute("select error_review_tag(%s, 'news_missed')", (item,))
