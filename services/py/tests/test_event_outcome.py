"""DP 2.17-2.18 event outcome settlement and conditional forecasts (AC-43, AC-44, AC-45; D-39; OQ-66).

All events, filings and quotes are SYNTHETIC (虚构): a fictional deal between co_nvda and a fictional target.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import pytest

from sr.calendar.calendar import et_to_utc
from sr.events.identity import deal_key
from sr.events.merge import EvidenceIn, attach_evidence
from sr.events.milestones import ensure_milestone
from sr.evidence.ingest import ingest
from sr.evidence.sources.base import RawDocument
from sr.settle import event_outcome as eo
from sr.settle.settle import quality_summary, settle
from sr.timeguard import LookaheadError
from tests.test_reaction_explain import make_quotes, ramp, visible
from tests.test_settle import BMV, LOCKED, NVDA, setup_models

DEADLINE = et_to_utc(date(2026, 12, 31), datetime.min.time().replace(hour=23, minute=59))
KEY = deal_key("co_nvda", "co_fictional_target", date(2026, 3, 1))
CLASSES = ["closing_confirmed", "termination_confirmed", "no_confirmation"]
EMPTY = pd.DataFrame({"received_at": pd.Series([], dtype="datetime64[ns, UTC]")})


def utc(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)  # type: ignore[misc]


class World:
    """Builds the synthetic deal: documents, evidence and milestones."""

    def __init__(self, conn, storage) -> None:  # type: ignore[no-untyped-def]
        self.conn, self.storage, self.n = conn, storage, 0
        self.event_id: str | None = None

    def evidence(
        self, source: str, published: datetime, claim: str, status: str = "primary_confirmed", lag_s: int = 60
    ) -> str:
        self.n += 1
        dv = ingest(
            self.conn,
            RawDocument(
                source_id=source,
                external_ref=f"synthetic-deal-{self.n}",
                title=f"synthetic {claim}",
                content=f"synthetic document {self.n}: {claim}".encode(),
                content_type="text/plain",
                received_at=published + timedelta(seconds=lag_s // 2),
                source_published_at=published,
                source_published_precision="s",
            ),
            now=published + timedelta(seconds=lag_s),
            storage=self.storage,
        ).doc_version_id
        r = attach_evidence(
            self.conn,
            KEY,
            "m_and_a",
            EvidenceIn(dv, claim, {"start": 0, "end": 10}, status, f"origin-{self.n}"),
            now=published,
        )
        self.event_id = r.event_id
        return r.evidence_id

    def milestone(self, mtype: str, at: datetime, evidence_ids: list[str]) -> str:
        assert self.event_id
        mid, _ = ensure_milestone(self.conn, self.event_id, mtype, at, True, evidence_ids=evidence_ids)
        return mid

    def start(self) -> str:
        """The deal exists from its (synthetic) announcement press release."""
        self.evidence("src_company_ir", utc(2026, 3, 1, 12), "agreement signed (synthetic)")
        assert self.event_id
        return self.event_id


def question(conn, event_id: str) -> str:  # type: ignore[no-untyped-def]
    return eo.define_event_target(
        conn,
        "tgt_evt_deal_close_v1",
        event_id,
        "截止 2026-12-31 23:59 ET 前是否完成交割（虚构）",
        DEADLINE,
        CLASSES,
        ["closing", "termination"],
        ["company_8k", "regulator_release", "court_order"],
        decision_body="SAMR / FTC (synthetic)",
    )


def predict(conn, pid: str, target_row_id: str, event_id: str, status: str = "published", **kw: Any) -> str:  # type: ignore[no-untyped-def]
    run = f"run_{pid}"
    pub = kw.pop("published_at", utc(2026, 12, 2, 15))
    conn.execute(
        """insert into prediction_runs (run_id, trigger_type, snapshot_id, feature_snapshot_id, model_version_id,
             calibration_version, baseline_model_version_id, publish_deadline, published_at, idempotency_key)
           values (%s, 'event', 'snap_t', 'f', 'mdl_t', 'c', 'mdl_b', %s, %s, %s)""",
        (run, pub, pub, run),
    )
    vals: dict[str, Any] = {
        "prediction_id": pid,
        "run_id": run,
        "target_row_id": target_row_id,
        "security_id": NVDA,
        "event_id": event_id,
        "status": status,
        "display_tier": "scenario_only",
        "is_primary": False,
        "sampling_rule": "event_first",
        "valid_until": DEADLINE,
        "locked": json.dumps(LOCKED),
        "published_at": pub,
    } | kw
    cols = list(vals)
    conn.execute(
        f"insert into predictions ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
        [vals[c] for c in cols],
    )
    return pid


def status(conn, pid: str) -> str:  # type: ignore[no-untyped-def]
    return str(
        conn.execute("select status from predictions where prediction_id = %s", (pid,)).fetchone()["status"]
    )


def n_settlements(conn, pid: str) -> int:  # type: ignore[no-untyped-def]
    return int(
        conn.execute(
            "select count(*) as n from prediction_settlements where prediction_id = %s", (pid,)
        ).fetchone()["n"]
    )


@pytest.fixture
def world(conn, doc_storage):  # type: ignore[no-untyped-def]
    setup_models(conn)
    return World(conn, doc_storage)


# ---------------------------------------------------------------- AC-43
def test_ac43_company_8k_confirms_closing_with_separate_times(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    tgt = question(conn, ev)
    pid = predict(
        conn, "pred_evt_close", tgt, ev, scenarios=json.dumps([{"outcome": c, "label": c} for c in CLASSES])
    )
    pr = world.evidence(
        "src_company_ir", utc(2026, 12, 9, 13), "closing completed (press release, synthetic)"
    )
    legal = utc(2026, 12, 9, 5, 1)  # the merger became effective 00:01 ET on Dec 9
    mid = world.milestone("closing", legal, [pr])
    assert (
        settle(conn, pid, EMPTY, utc(2026, 12, 9, 20)).status == "not_due"
    )  # a press release is not official
    filed = utc(2026, 12, 10, 21, 5)  # the 8-K is filed the next day
    k8 = world.evidence("src_sec_edgar", filed, "8-K item 2.01 completion of acquisition (synthetic)")
    conn.execute(
        "update event_milestones set evidence_ids = evidence_ids || %s where milestone_id = %s", ([k8], mid)
    )
    # not yet visible: the filing became available 60 s after it was published
    assert settle(conn, pid, EMPTY, filed + timedelta(seconds=30)).status == "not_due"
    r = settle(conn, pid, EMPTY, utc(2026, 12, 11, 14))
    assert r.status == "settled" and r.row is not None
    assert (r.row["event_outcome"], r.row["outcome_class"], r.row["invalid_reason"]) == (
        "closing_confirmed",
        "closing_confirmed",
        None,
    )
    assert (
        r.row["public_confirmation_at"] == filed and r.row["legal_effective_at"] == legal
    )  # recorded separately
    assert (
        r.row["settlement_evidence_ids"] == [k8] and r.row["hit"] is None
    )  # scenario only: no probabilities
    assert "company_8k" in r.row["reason_text"]
    assert status(conn, pid) == "settled"
    again = settle(conn, pid, EMPTY, utc(2026, 12, 12, 14))
    assert again.status == "unchanged" and n_settlements(conn, pid) == 1


def test_ac43_no_milestone_by_deadline_is_no_confirmation(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_none", question(conn, ev), ev)
    assert settle(conn, pid, EMPTY, DEADLINE - timedelta(hours=1)).status == "not_due"
    assert (
        settle(conn, pid, EMPTY, DEADLINE + timedelta(minutes=30)).status == "not_due"
    )  # late-document grace
    r = settle(conn, pid, EMPTY, DEADLINE + timedelta(hours=2))
    assert r.status == "settled" and r.row is not None
    assert r.row["event_outcome"] == "no_confirmation" and r.row["invalid_reason"] is None  # not unsettleable
    assert status(conn, pid) == "settled"


def test_ac43_official_sources_conflict_goes_to_manual_review(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_conflict", question(conn, ev), ev)
    a = world.evidence("src_sec_edgar", utc(2026, 12, 15, 21), "8-K: closing completed (synthetic)")
    b = world.evidence(
        "src_federal_register", utc(2026, 12, 16, 14), "regulator: transaction prohibited (synthetic)"
    )
    world.milestone("closing", utc(2026, 12, 15, 20), [a])
    world.milestone("termination", utc(2026, 12, 16, 14), [b])
    r = settle(conn, pid, EMPTY, DEADLINE + timedelta(hours=2))
    assert (
        r.status == "manual_review"
        and "closing_confirmed" in r.detail
        and "termination_confirmed" in r.detail
    )
    assert n_settlements(conn, pid) == 0 and status(conn, pid) == "published"  # never settled automatically
    m = eo.resolve_manually(
        conn,
        pid,
        "termination_confirmed",
        "reviewer-1",
        DEADLINE + timedelta(days=1),
        "合成审核：监管禁令优先",
        [b],
    )
    assert (
        m.status == "settled" and m.row is not None and "Manual review (reviewer-1)" in m.row["reason_text"]
    )
    with pytest.raises(ValueError):
        eo.resolve_manually(conn, pid, "outperform", "reviewer-1", DEADLINE, "not a class")


def test_conflicting_official_evidence_is_manual_review(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_conflicting", question(conn, ev), ev)
    a = world.evidence(
        "src_sec_edgar", utc(2026, 12, 15, 21), "8-K: closing (disputed, synthetic)", "conflicting"
    )
    world.milestone("closing", utc(2026, 12, 15, 20), [a])
    assert settle(conn, pid, EMPTY, utc(2026, 12, 16)).status == "manual_review"


def test_confirmed_only_after_deadline_is_judged_on_public_confirmation(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_late", question(conn, ev), ev)
    legal = utc(2026, 12, 31, 20)  # legally effective before the deadline …
    filed = utc(2027, 1, 4, 21)  # … but publicly confirmed only after it
    k8 = world.evidence("src_sec_edgar", filed, "8-K completion (synthetic)")
    world.milestone("closing", legal, [k8])
    r = settle(conn, pid, EMPTY, utc(2027, 1, 5, 14))
    assert r.row is not None and r.row["event_outcome"] == "no_confirmation"
    assert r.row["public_confirmation_at"] == filed and r.row["legal_effective_at"] == legal
    assert "judged by public confirmation time" in r.row["reason_text"]


def test_milestone_with_only_unofficial_sources_is_unsettleable(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_unverified", question(conn, ev), ev)
    pr = world.evidence(
        "src_company_ir", utc(2026, 12, 20, 13), "deal closed (press release only, synthetic)"
    )
    world.milestone("closing", utc(2026, 12, 20, 13), [pr])
    r = settle(conn, pid, EMPTY, DEADLINE + timedelta(hours=2))
    assert (
        r.status == "unsettleable" and r.row is not None and r.row["invalid_reason"] == "source_unverifiable"
    )


def test_event_probabilities_get_brier_and_hit(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    probs = {"closing_confirmed": 0.6, "termination_confirmed": 0.1, "no_confirmation": 0.3}
    pid = predict(
        conn,
        "pred_evt_probs",
        question(conn, ev),
        ev,
        probabilities=json.dumps(probs),
        predicted_class="closing_confirmed",
        display_tier="internal_shadow",
    )
    k8 = world.evidence("src_sec_edgar", utc(2026, 12, 10, 21), "8-K completion (synthetic)")
    world.milestone("closing", utc(2026, 12, 10, 20), [k8])
    r = settle(conn, pid, EMPTY, utc(2026, 12, 11))
    assert r.row is not None and r.row["hit"] is True
    assert r.row["brier"] == pytest.approx(0.4**2 + 0.1**2 + 0.3**2)


# ---------------------------------------------------------------- AC-44
def test_ac44_regulatory_clearance_is_not_closing(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    pid = predict(conn, "pred_evt_clearance", question(conn, ev), ev)
    rel = world.evidence(
        "src_federal_register", utc(2026, 12, 5, 15), "regulator approves the merger (synthetic)"
    )
    world.milestone("regulatory_clearance", utc(2026, 12, 5, 15), [rel])
    assert settle(conn, pid, EMPTY, utc(2026, 12, 6)).status == "not_due"  # approval alone settles nothing
    r = settle(conn, pid, EMPTY, DEADLINE + timedelta(hours=2))
    assert r.row is not None and r.row["event_outcome"] == "no_confirmation"  # never closing_confirmed
    kinds = [
        m["milestone_type"]
        for m in conn.execute("select milestone_type from event_milestones where event_id = %s", (ev,))
    ]
    assert kinds == ["regulatory_clearance"]
    with pytest.raises(ValueError):  # a question cannot be resolved by an approval milestone
        eo.define_event_target(
            conn, "tgt_evt_bad_v1", ev, "q", DEADLINE, CLASSES, ["regulatory_clearance"], ["company_8k"]
        )


# ---------------------------------------------------------------- AC-45
def conditional(conn, ev: str, deadline: datetime) -> str:  # type: ignore[no-untyped-def]
    return eo.define_conditional_target(
        conn, "tgt_cond_deal_terminated_to_close_v1", ev, "termination_confirmed", deadline
    )


def cond_prediction(conn, pid: str, tgt: str, ev: str, deadline: datetime) -> str:  # type: ignore[no-untyped-def]
    probs = {"outperform": 0.2, "flat": 0.3, "underperform": 0.5}
    return predict(
        conn,
        pid,
        tgt,
        ev,
        probabilities=json.dumps(probs),
        predicted_class="underperform",
        sigma_hat_pp=0.6,
        threshold_pp=0.15,
        display_tier="internal_shadow",
        sampling_rule="on_demand",
        valid_until=deadline,  # D-41: a conditional forecast is valid until its trigger deadline
    )


def test_ac45_not_triggered_is_outside_hit_rate(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    deadline = utc(2026, 12, 20, 4, 59)
    tgt = conditional(conn, ev, deadline)
    pid = cond_prediction(conn, "pred_cond_none", tgt, ev, deadline)
    assert settle(conn, pid, EMPTY, utc(2026, 12, 10)).status == "not_due"
    assert status(conn, pid) == "awaiting_trigger"  # DC §5: published -> awaiting_trigger
    r = settle(conn, pid, EMPTY, deadline + timedelta(hours=2))
    assert r.status == "not_triggered" and r.row is not None
    assert r.row["triggered"] is False and r.row["outcome_class"] is None and r.row["hit"] is None
    assert status(conn, pid) == "not_triggered"
    q = quality_summary(conn, tgt)
    assert q["n_settled"] == 0 and q["hit_rate"] is None  # not in the hit-rate denominator
    assert q["trigger_rate"] == {"triggered": 0, "denominator": 1, "value": 0.0}  # 0/1
    assert eo.trigger_rate(conn, [tgt]) == {
        "metric": "trigger_rate",
        "value": 0.0,
        "triggered": 0,
        "denominator": 1,
    }
    assert settle(conn, pid, EMPTY, deadline + timedelta(days=1)).status == "not_settleable"


def deal_day_quotes(conn, trigger: datetime, end: datetime) -> pd.DataFrame:  # type: ignore[no-untyped-def]
    from sr.settle.settle import weights_for

    w = weights_for(conn, BMV)
    t0, close = (
        trigger + timedelta(seconds=1),
        et_to_utc(date(2026, 12, 2), datetime.min.time().replace(hour=16)),
    )
    paths = {NVDA: ramp(100, 99, t0, close)} | {
        p: ramp(50, 50, t0, close) for p in w
    }  # -1 % vs a flat basket
    return make_quotes(paths, trigger - timedelta(minutes=25), end)


def test_ac45_triggered_starts_at_first_sync_quote_after_trigger(conn, world) -> None:  # type: ignore[no-untyped-def]
    ev = world.start()
    deadline = utc(2026, 12, 20, 4, 59)
    tgt = conditional(conn, ev, deadline)
    pid = cond_prediction(conn, "pred_cond_fired", tgt, ev, deadline)
    trigger = utc(2026, 12, 2, 20)  # 15:00 ET: the 8-K announcing termination is published
    k8 = world.evidence(
        "src_sec_edgar", trigger, "8-K item 1.02 termination of merger agreement (synthetic)", lag_s=0
    )
    world.milestone("termination", trigger, [k8])
    close = utc(2026, 12, 2, 21)
    q = deal_day_quotes(conn, trigger, close + timedelta(minutes=1))
    assert settle(
        conn, pid, visible(q, trigger - timedelta(minutes=1)), trigger - timedelta(minutes=1)
    ).status == ("not_due")
    assert status(conn, pid) == "awaiting_trigger"
    a1 = trigger + timedelta(seconds=40)
    assert settle(conn, pid, visible(q, a1), a1).status == "not_due"  # t0 attached, window not over
    p = conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone()
    assert p["status"] == "awaiting_settlement"
    t0 = conn.execute(
        "select quote_ts from reference_quotes where quote_id = %s", (p["t0_quote_id"],)
    ).fetchone()
    assert (
        trigger < t0["quote_ts"] <= trigger + timedelta(seconds=2)
    )  # first sync qualifying quote after trigger
    assert p["target_end_at"] == close and p["valid_until"] == deadline
    with pytest.raises(LookaheadError):
        settle(conn, pid, q, a1)  # quotes received after the run time are refused
    done = close + timedelta(minutes=1)
    r = settle(conn, pid, visible(q, done), done)
    assert r.status == "settled" and r.row is not None
    assert r.row["triggered"] is True and r.row["triggered_at"] == trigger
    assert r.row["outcome_class"] == "underperform" and r.row["hit"] is True
    assert r.row["relative_return_pp"] == pytest.approx(-1.0, abs=0.01)
    q2 = quality_summary(conn, tgt)
    assert q2["n_settled"] == 1 and q2["trigger_rate"]["value"] == 1.0


def test_trigger_outside_hours_rolls_to_next_open(conn) -> None:  # type: ignore[no-untyped-def]
    tg = {"min_remaining_min": 15}
    p: dict[str, Any] = {}
    nxt_open = utc(2026, 12, 3, 14, 30)
    assert eo.search_start(p, tg, utc(2026, 12, 2, 20, 50)) == nxt_open  # 15:50 ET: < 15 min to the close
    assert eo.search_start(p, tg, utc(2026, 12, 2, 22)) == nxt_open  # after hours
    assert eo.search_start(p, tg, utc(2026, 12, 3, 12)) == nxt_open  # pre-market, same day
    assert eo.search_start(p, tg, utc(2026, 12, 2, 20, 45)) == utc(
        2026, 12, 2, 20, 45
    )  # 15:45 ET still counts
    assert eo.search_start(p, tg, utc(2026, 12, 5, 15)) == utc(2026, 12, 7, 14, 30)  # Saturday -> Monday


def test_unknown_condition_outcome_rejected(conn) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        eo.define_conditional_target(conn, "tgt_cond_bad_v1", "evt_x", "won", DEADLINE)


def test_settle_due_job_handles_event_and_conditional_tracks(conn, world) -> None:  # type: ignore[no-untyped-def]
    """The worker's settle_due handler: event questions read no quotes; conditional ones read the trigger window."""
    from sr.jobs.handlers import LiveContext, make_handlers
    from sr.jobs.queue import Job

    class Store:
        def __init__(self, q: pd.DataFrame) -> None:
            self.q, self.calls = q, []

        def quotes_1s(self, ids, start, end):  # type: ignore[no-untyped-def]
            self.calls.append((start, end))
            return self.q[(self.q["ts"] >= pd.Timestamp(start)) & (self.q["ts"] <= pd.Timestamp(end))][
                ["ts", "security_id", "quote_ts", "received_at", "bid", "ask", "last", "halted", "luld_pause"]
            ]

    ev = world.start()
    deadline = utc(2026, 12, 20, 4, 59)
    evt = predict(conn, "pred_evt_job", question(conn, ev), ev)
    cnd = cond_prediction(conn, "pred_cond_job", conditional(conn, ev, deadline), ev, deadline)
    trigger = utc(2026, 12, 2, 20)
    k8 = world.evidence("src_sec_edgar", trigger, "8-K termination (synthetic)", lag_s=0)
    world.milestone("termination", trigger, [k8])
    store = Store(deal_day_quotes(conn, trigger, utc(2026, 12, 2, 21, 1)))
    now = {"t": trigger + timedelta(seconds=40)}
    h = make_handlers(LiveContext(store, {}, lambda: now["t"]))["settle_due"]

    def job(pid: str) -> Job:
        return Job(f"job_{pid}", "settle_due", {"prediction_id": pid}, 1, 5, None, now["t"])

    h(conn, job(evt), now["t"])
    assert (
        store.calls == [] and n_settlements(conn, evt) == 1
    )  # termination confirmed: settled, no quotes read
    h(conn, job(cnd), now["t"])
    assert status(conn, cnd) == "awaiting_settlement" and len(store.calls) == 1
    now["t"] = utc(2026, 12, 2, 21, 1)
    h(conn, job(cnd), now["t"])
    assert status(conn, cnd) == "settled"
