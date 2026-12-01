"""Phase 6 · signals, backtests with costs, paper trading (contract-1.1; DP 6.01-6.10; AC-69..AC-76; roadmap-0.3 §2;
OQ-76). SYNTHETIC data (虚构): the Phase 5 synthetic daily bars (strong planted signal) and a zero-signal control."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg
import pytest

from sr.backtest.costs import CostModel
from sr.backtest.engine import simulate
from sr.backtest.run import apply_signal_gate, run_backtest
from sr.backtest.walkforward import folds, oos_forecasts
from sr.config import load
from sr.horizon.bars import SyntheticDailyBars, ingest_bars, with_index
from sr.horizon.dataset import build_dataset, build_frame
from sr.horizon.features import publish_at
from sr.horizon.forecast import publish_session
from sr.horizon.train import train
from sr.ids import new_id
from sr.jobs.scheduler import enqueue_signal_paper
from sr.signals import definitions as defs
from sr.signals.paper import run_paper_session
from sr.signals.rules import Context, InvalidRules, decide, exit_reason, validate

ALL = [f"sec_{t.lower()}" for t in load("benchmarks")["semis_peer_v1"]["constituents"]]
PILOTS = ["sec_nvda", "sec_amd", "sec_avgo", "sec_mu"]
START, END = date(2016, 1, 4), date(2026, 12, 31)
AS_OF = datetime(2026, 11, 28, tzinfo=UTC)
RULES = load("signals")["example_definition"]["rules"]
W = {s: {p: 1 / 11 for p in ALL if p != s} for s in PILOTS}


def bars(signal: float, end: date = date(2026, 11, 27)) -> pd.DataFrame:
    return with_index(SyntheticDailyBars(ALL, START, end, seed=3, signal=signal).bars(ALL, START, end))


@pytest.fixture(scope="module")
def strong() -> pd.DataFrame:
    return bars(6.0)


@pytest.fixture(scope="module")
def strong_oos(strong) -> tuple[pd.DataFrame, pd.DataFrame]:  # type: ignore[no-untyped-def]
    f = build_frame(strong, W, "close_5d", AS_OF)
    return f, oos_forecasts(f)


def pivots(b: pd.DataFrame):  # type: ignore[no-untyped-def]
    p = lambda c: b.pivot(index="session_date", columns="security_id", values=c).sort_index()  # noqa: E731
    return p("tr_index"), p("volume").astype(float), p("close")


# ---------------------------------------------------------------- AC-69 rules (no DB)
def test_ac69_rules_need_six_elements_and_never_close_20d() -> None:
    validate(RULES, ["close_1d", "close_5d"])
    with pytest.raises(InvalidRules, match="missing exit"):
        validate({k: v for k, v in RULES.items() if k != "exit"}, ["close_5d"])
    with pytest.raises(InvalidRules, match="close_20d never feeds signals"):
        validate(RULES | {"entry": RULES["entry"] | {"target": "close_20d"}}, ["close_1d", "close_5d"])
    probs = {"outperform": 0.62, "flat": 0.18, "underperform": 0.20}
    d = decide(RULES, probs, 3.0, Context())
    assert d.action == "enter" and d.direction == "long" and d.max_hold_sessions == 5
    assert (
        d.size_pct == pytest.approx(2.0 / 3.0)
        and d.stop_rel_pp == pytest.approx(-4.5)
        and d.take_rel_pp == pytest.approx(6.0)
    )
    assert (
        decide(RULES, {"outperform": 0.2, "flat": 0.2, "underperform": 0.6}, 3.0, Context()).direction
        == "short"
    )
    assert (
        decide(RULES, {"outperform": 0.45, "flat": 0.2, "underperform": 0.35}, 3.0, Context()).reasons[
            "blocked"
        ]
        == []
    )
    for ctx, why in ((Context(data_quality="stale"), "data_quality_stale"), (Context(new_event=True), "new_event"),
                     (Context(model_live=False), "model_not_live"), (Context(drift_alert=True), "drift_alert"),
                     (Context(event_count_5d=3), "too_many_events")):  # fmt: skip
        r = decide(RULES, probs, 3.0, ctx)
        assert r.action == "no_entry" and why in r.reasons["blocked"]
    assert exit_reason(-4.6, 1, -4.5, 6.0, 5) == "stop" and exit_reason(6.1, 1, -4.5, 6.0, 5) == "take"
    assert exit_reason(0.1, 5, -4.5, 6.0, 5) == "max_hold" and exit_reason(0.1, 2, -4.5, 6.0, 5) is None
    assert exit_reason(0.1, 2, -4.5, 6.0, 5, ["model_not_live"]) == "invalidated:model_not_live"


# ---------------------------------------------------------------- AC-70 costs (no DB)
def test_ac70_costs_per_leg_and_a_zero_edge_book_only_pays_costs() -> None:
    c = CostModel.load()
    buy, sell = c.leg_bp("sec_nvda", "buy"), c.leg_bp("sec_nvda", "sell")
    assert buy == pytest.approx(0.5 + 1.5 + 2.0) and sell == pytest.approx(
        buy + 0.28 + 0.02
    )  # fees on sells only
    rt = c.round_trip_bp("sec_nvda", "long", True, 5)
    assert rt == pytest.approx(2 * (buy + sell) + 30 * 5 / 252)  # both legs, borrow on the basket short
    assert c.round_trip_bp("sec_nvda", "long", False, 5) == pytest.approx(buy + sell)  # long only: no borrow
    # identical prices for every security -> relative returns are 0: each trade loses exactly its cost
    days = [
        s.session_date
        for s in __import__("sr.calendar", fromlist=["x"])
        .get_calendar()
        .open_sessions(date(2026, 1, 5), date(2026, 6, 30))
    ]
    idx = pd.DataFrame({s: np.linspace(1, 1.2, len(days)) for s in ALL}, index=days)
    oos = pd.DataFrame([{"security_id": "sec_nvda", "session_date": d, "probabilities": {"outperform": 0.7, "flat": 0.1, "underperform": 0.2},
                         "sigma_hat_pp": 3.0, "event_count_5d": 0.0, "model_ref": "m"} for d in days[:60]])  # fmt: skip
    r = simulate(oos, idx, {"sec_nvda": W["sec_nvda"]}, RULES, c, 8, n_resamples=200)
    assert r.trades and all(t.gross_ret_pp == pytest.approx(0, abs=1e-12) for t in r.trades)
    assert all(t.net_ret_pp == pytest.approx(-t.cost_pp) for t in r.trades)
    assert r.metrics["total_return_pct"] < 0 and r.metrics["mean_daily_return_ci95"][1] <= 0


# ---------------------------------------------------------------- AC-71 walk-forward (no DB)
def test_ac71_walk_forward_is_out_of_sample(strong, strong_oos) -> None:  # type: ignore[no-untyped-def]
    f, oos = strong_oos
    days = sorted(f["session_date"].unique())
    fs = folds(days)
    assert fs[0][0] == days[756] and len(oos) > 0 and oos["session_date"].min() >= days[756]
    for fold, g in oos.groupby("fold"):
        start = fs[int(fold)][0]
        assert g["session_date"].min() >= start
        assert pd.Timestamp(g["train_last_label_end"].iloc[0]) <= pd.Timestamp(
            publish_at(start)
        )  # labels known by then
    assert (oos["session_date"].nunique()) >= load("gates/signal-0.1")["backtest"]["oos_sessions_min"]
    # changing what happens AFTER a fold starts never changes that fold's forecasts
    k = 10
    start = fs[k][0]
    f2 = f.copy()
    later = f2["session_date"] >= start
    f2.loc[later, "label"] = "flat"
    f2.loc[later, "relative_pp"] = 0.0
    o2 = oos_forecasts(f2)
    a = oos[oos["fold"] == k].sort_values(["security_id", "session_date"])
    b = o2[o2["fold"] == k].sort_values(["security_id", "session_date"])
    np.testing.assert_allclose(np.asarray(a["probabilities"].map(lambda p: p["outperform"]).tolist()),
                               np.asarray(b["probabilities"].map(lambda p: p["outperform"]).tolist()))  # fmt: skip


# ---------------------------------------------------------------- AC-72 engine + gate (no DB)
def test_ac72_gate_passes_a_real_edge_and_refuses_no_edge_or_costly_books(strong, strong_oos) -> None:  # type: ignore[no-untyped-def]
    _, oos = strong_oos
    idx, vol, close = pivots(strong)
    r = simulate(oos, idx, W, RULES, CostModel.load(), 8, vol, close, 1e6, n_resamples=500)
    m = r.metrics
    assert m["oos_sessions"] >= 126 and m["n_trades"] >= 30 and m["mean_daily_return_ci95"][0] > 0
    assert apply_signal_gate(m).result == "pass"
    assert r.daily["drawdown"].le(0).all() and r.daily["equity"].iloc[-1] == pytest.approx(
        1 + m["total_return_pct"] / 100
    )
    assert all(t.exit_reason in ("stop", "take", "max_hold") for t in r.trades)
    # no edge: the same rules on bars without the planted signal only pay costs
    flat = bars(0.0)
    f0 = build_frame(flat, W, "close_5d", AS_OF)
    i0, v0, c0 = pivots(flat)
    r0 = simulate(oos_forecasts(f0), i0, W, RULES, CostModel.load(), 8, v0, c0, 1e6, n_resamples=500)
    assert apply_signal_gate(r0.metrics).failed_conditions == ["excess_return_ci_lower_not_above_0"]
    # a ten-times dearer market eats the edge
    dear = CostModel({**CostModel.load().cfg, "slippage_bp": 60.0})
    rd = simulate(oos, idx, W, RULES, dear, 8, vol, close, 1e6, n_resamples=500)
    assert (
        rd.metrics["mean_daily_return"] < m["mean_daily_return"]
        and "excess_return_ci_lower_not_above_0" in apply_signal_gate(rd.metrics).failed_conditions
    )
    g = apply_signal_gate(m | {"max_drawdown_pct": 12.0, "max_adv_participation": 0.05, "oos_sessions": 100})
    assert set(g.failed_conditions) == {"max_drawdown_gt_10pct", "capacity_exceeded", "oos_sessions_lt_126"}


# ---------------------------------------------------------------- DB
def frozen(conn) -> str:  # type: ignore[no-untyped-def]
    rows = conn.execute("select to_jsonb(p) p from predictions p order by prediction_id").fetchall()
    rows += conn.execute(
        "select to_jsonb(s) p from prediction_settlements s order by settlement_id"
    ).fetchall()
    return hashlib.sha256(
        json.dumps([r["p"] for r in rows], sort_keys=True, default=str).encode()
    ).hexdigest()


@pytest.fixture
def book(conn, tmp_path):  # type: ignore[no-untyped-def]
    """SYNTHETIC: 11 years of bars, a close_5d model live through a deployment, an example definition pinned to it."""
    src = SyntheticDailyBars(ALL, START, END, seed=3, signal=6.0)
    ingest_bars(conn, src.bars(ALL, START, END), src.source_id)
    ds = build_dataset(conn, PILOTS, "close_5d", START, END, AS_OF, out_dir=tmp_path)
    m = train(conn, ds.dataset_version_id, out_dir=tmp_path)
    conn.execute(
        """insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note,
               effective_at, audience, state) values (%s, 'close_5d', '{}', %s, 'u_rev', 'SYNTHETIC live', now(), 'internal', 'active')""",
        (new_id("dep"), m.model_version_id),
    )
    conn.execute(
        "update model_versions set status = 'live' where model_version_id = %s", (m.model_version_id,)
    )
    did = defs.create_definition(conn, "close5d_relative_example", RULES, [m.model_version_id], "u_res")
    return {"definition": did, "model": m.model_version_id}


def test_ac69_definitions_are_frozen_versions(conn, book) -> None:  # type: ignore[no-untyped-def]
    d = conn.execute(
        "select *, input_targets::text[] targets from signal_definitions where signal_definition_id = %s",
        (book["definition"],),
    ).fetchone()
    assert (
        d["status"] == "draft"
        and d["version"] == 1
        and d["targets"] == ["close_5d"]
        and d["cost_model_version"] == "cost-0.1"
    )
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute(
            "update signal_definitions set rules = '{}' where signal_definition_id = %s",
            (book["definition"],),
        )
    v2 = defs.create_definition(conn, "close5d_relative_example", RULES | {"exit": RULES["exit"] | {"max_hold_sessions": 3}},
                                [book["model"]], "u_res")  # fmt: skip
    r = conn.execute(
        "select version, supersedes_definition_id from signal_definitions where signal_definition_id = %s",
        (v2,),
    ).fetchone()
    assert r == {"version": 2, "supersedes_definition_id": book["definition"]}
    with pytest.raises(ValueError, match="not a close_1d model"):
        defs.create_definition(
            conn, "x", RULES | {"entry": RULES["entry"] | {"target": "close_1d"}}, [book["model"]], "u_res"
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""insert into signal_definitions (signal_definition_id, name, version, rules, input_targets, input_model_version_ids,
                        cost_model_version, gate_config_version, created_by) values ('sigdef_x', 'x', 1, %s, '{close_20d}', '{}',
                        'cost-0.1', 'signal-0.1', 'u')""", (json.dumps(RULES),))  # fmt: skip
    assert (
        conn.execute("select count(*) n from audit_log where action = 'signal_defined'").fetchone()["n"] == 2
    )


def test_ac73_ac75_backtest_paper_book_and_approval(conn, book, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    did = book["definition"]
    bt = run_backtest(conn, did, PILOTS, START, date(2026, 11, 27), AS_OF)
    assert bt.gate.result == "pass", bt.gate.failed_conditions
    assert run_backtest(conn, did, PILOTS, START, date(2026, 11, 27), AS_OF).reused
    row = conn.execute(
        "select * from backtest_runs where backtest_run_id = %s", (bt.backtest_run_id,)
    ).fetchone()
    assert (
        row["cost_model_version"] == "cost-0.1"
        and row["metrics"]["gate"]["paper_sessions_min"] == 63
        and len(row["folds"]) > 20
    )
    n_tr = conn.execute(
        "select count(*) n from backtest_trades where backtest_run_id = %s", (bt.backtest_run_id,)
    ).fetchone()["n"]
    assert n_tr == bt.result.metrics["n_trades"]
    assert (
        conn.execute(
            "select status from signal_definitions where signal_definition_id = %s", (did,)
        ).fetchone()["status"]
        == "backtested"
    )
    # paper trading is off until a person turns it on
    with pytest.raises(PermissionError):
        defs.start_paper(conn, did, "u_res")
    assert enqueue_signal_paper(conn, date(2026, 12, 2)) == []
    monkeypatch.setitem(load("signals"), "paper_enabled", True)  # a person turned it on (test only)
    defs.start_paper(conn, did, "u_res")
    before = None
    days = [date(2026, 12, d) for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15)]
    for day in days:
        for s in PILOTS:
            publish_session(conn, s, day, targets=["close_5d"])
        if before is None:
            before = frozen(conn)
        res = run_paper_session(conn, did, day, publish_at(day) + timedelta(hours=1))
        assert res.signals == 4  # one per pilot per session
    after_pub = frozen(conn)
    # the book: signals name their forecasts; entries fill at the NEXT official close; positions close by the rules
    sig = conn.execute("select * from signals where signal_definition_id = %s and action = 'enter' order by session_date limit 1",
                       (did,)).fetchone()  # fmt: skip
    assert sig is not None and len(sig["prediction_ids"]) == 1
    p = conn.execute(
        "select * from predictions where prediction_id = %s", (sig["prediction_ids"][0],)
    ).fetchone()
    assert p["published_at"] == publish_at(sig["session_date"]) and p["target_row_id"] == "tgt_close_5d_v1"
    o = conn.execute("select o.*, f.price, f.cost_bp, f.modeled_cost_bp, f.fill_ts from paper_orders o join paper_fills f using (paper_order_id) "
                     "where o.signal_id = %s", (sig["signal_id"],)).fetchone()  # fmt: skip
    assert o["reason"] == "entry" and o["session_date"] > sig["session_date"] and o["order_type"] == "moc"
    bar = conn.execute("select close, official_close_ts from daily_bars where security_id = %s and session_date = %s",
                       (sig["security_id"], o["session_date"])).fetchone()  # fmt: skip
    assert (
        float(o["price"]) == pytest.approx(float(bar["close"])) and o["fill_ts"] == bar["official_close_ts"]
    )
    assert float(o["cost_bp"]) == pytest.approx(
        float(o["modeled_cost_bp"])
    )  # no NBBO yet: realised = modelled
    closed = conn.execute(
        "select * from paper_positions where signal_definition_id = %s and status = 'closed'", (did,)
    ).fetchall()
    assert closed and all(c["exit_reason"] in ("stop", "take", "max_hold") for c in closed)
    perf = conn.execute(
        "select * from signal_performance where signal_definition_id = %s and mode = 'paper' order by session_date",
        (did,),
    ).fetchall()
    assert [r["session_date"] for r in perf] == days and all(r["drawdown"] <= 0 for r in perf)
    # idempotent: running a session again adds nothing
    n0 = conn.execute(
        "select (select count(*) from signals) + (select count(*) from paper_orders) + (select count(*) from paper_fills) n"
    ).fetchone()["n"]
    run_paper_session(conn, did, days[-1], publish_at(days[-1]) + timedelta(hours=2))
    assert (
        conn.execute(
            "select (select count(*) from signals) + (select count(*) from paper_orders) + (select count(*) from paper_fills) n"
        ).fetchone()["n"]
        == n0
    )
    assert frozen(conn) == after_pub  # the book never writes forecasts or settlements
    # approval: not before 63 paper sessions
    with pytest.raises(psycopg.errors.Error, match="paper_sessions_lt_63"):
        defs.submit(conn, did, bt.backtest_run_id, "u_res")
    for i in range(70):  # SYNTHETIC: fill the clock with sessions inside the backtest's band
        conn.execute(
            """insert into signal_performance (signal_definition_id, mode, session_date, ref_id, daily_net_return, equity, drawdown,
                   n_open, turnover, deviation, computed_at) values (%s, 'paper', %s, 'paper', %s, 1, 0, 0, 0, %s, now())""",
            (did, date(2027, 1, 4) + timedelta(days=i), bt.result.metrics["mean_daily_return"],
             json.dumps({"ok": True}) if i == 69 else None),
        )  # fmt: skip
    defs.submit(conn, did, bt.backtest_run_id, "u_res", "SYNTHETIC")
    with pytest.raises(psycopg.errors.Error, match="cannot approve their own"):
        defs.approve(conn, did, "u_res", "self")
    defs.approve(conn, did, "u_rev", "SYNTHETIC: signed by researcher and reviewer")
    st = conn.execute(
        "select status from signal_definitions where signal_definition_id = %s", (did,)
    ).fetchone()["status"]
    assert st == "approved"
    acts = [
        r["action"]
        for r in conn.execute(
            "select action from audit_log where object_id = %s order by at", (did,)
        ).fetchall()
    ]
    assert {
        "signal_defined",
        "signal_backtested",
        "signal_paper_started",
        "signal_submitted",
        "signal_approved",
    } <= set(acts)
    assert (
        conn.execute(
            "select count(*) n from paper_orders o where o.status = 'open' and o.order_type <> 'moc'"
        ).fetchone()["n"]
        == 0
    )


def test_ac74_ac75_invalidation_and_retiming(conn, book, monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    did = book["definition"]
    run_backtest(conn, did, PILOTS, START, date(2026, 11, 27), AS_OF)
    monkeypatch.setitem(load("signals"), "paper_enabled", True)
    defs.start_paper(conn, did, "u_res")
    day = date(2026, 12, 2)
    for s in PILOTS:
        publish_session(conn, s, day, targets=["close_5d"])
    conn.execute("insert into alerts (alert_id, severity, kind, ref, opened_at, message) values ('alert_t', 'warning', 'drift', %s, now(), 'SYNTHETIC')",
                 (f"close_5d|{book['model']}",))  # fmt: skip
    run_paper_session(conn, did, day, publish_at(day) + timedelta(hours=1))
    sigs = conn.execute(
        "select action::text a, reasons from signals where signal_definition_id = %s", (did,)
    ).fetchall()
    assert sigs and all(s["a"] == "no_entry" and "drift_alert" in s["reasons"]["blocked"] for s in sigs)
    # the model the rules read stops being live: no submission (a model change restarts the paper clock)
    conn.execute(
        "update model_deployments set state = 'rolled_back', rollback_reason = 'SYNTHETIC' where to_model_version_id = %s",
        (book["model"],),
    )
    bt = conn.execute(
        "select backtest_run_id from backtest_runs where signal_definition_id = %s", (did,)
    ).fetchone()["backtest_run_id"]
    for i in range(70):
        conn.execute("""insert into signal_performance (signal_definition_id, mode, session_date, ref_id, daily_net_return, equity, drawdown,
                        n_open, turnover, deviation, computed_at) values (%s, 'paper', %s, 'paper', 0, 1, 0, 0, 0, %s, now())""",
                     (did, date(2027, 1, 4) + timedelta(days=i), json.dumps({"ok": True})))  # fmt: skip
    with pytest.raises(psycopg.errors.Error, match="input_model_not_live"):
        defs.submit(conn, did, bt, "u_res")


def test_ac76_off_by_default_and_never_on_by_itself(conn) -> None:  # type: ignore[no-untyped-def]
    assert load("signals")["paper_enabled"] is False
    assert enqueue_signal_paper(conn, date(2026, 12, 2)) == []
    with pytest.raises(PermissionError):
        run_paper_session(conn, "sigdef_x", date(2026, 12, 2), datetime(2026, 12, 2, 23, tzinfo=UTC))
    from sr.cli import main

    assert main(["signals", "paper", "--definition", "sigdef_x"]) == 2
    assert main(["signals", "start-paper", "--definition", "sigdef_x"]) == 2


def test_solo_review_of_a_signal_definition_after_24_hours(conn, book) -> None:  # type: ignore[no-untyped-def]
    """OQ-82 (shadow phase): the submitter may approve their own definition 24 h or more after submitting; it is
    recorded in solo_reviews. SYNTHETIC."""
    did = book["definition"]
    bt = run_backtest(conn, did, PILOTS, START, date(2026, 11, 27), AS_OF)
    assert bt.gate.result == "pass" and bt.gate.meta["allow_solo_review"] is True
    conn.execute("update signal_definitions set status = 'paper' where signal_definition_id = %s", (did,))
    for i in range(70):  # SYNTHETIC paper clock
        conn.execute(
            """insert into signal_performance (signal_definition_id, mode, session_date, ref_id, daily_net_return, equity, drawdown,
                   n_open, turnover, deviation, computed_at) values (%s, 'paper', %s, 'paper', %s, 1, 0, 0, 0, %s, now())""",
            (did, date(2027, 1, 4) + timedelta(days=i), bt.result.metrics["mean_daily_return"],
             json.dumps({"ok": True}) if i == 69 else None),
        )  # fmt: skip
    defs.submit(conn, did, bt.backtest_run_id, "u_me", "SYNTHETIC")
    with pytest.raises(psycopg.errors.Error, match="cannot approve their own signal definition yet"):
        defs.approve(conn, did, "u_me", "too soon")
    conn.execute(
        "set session_replication_role = replica"
    )  # test-only time travel past the append-only guards
    conn.execute("update audit_log set at = now() - interval '25 hours' where object_id = %s and action = 'signal_submitted'",
                 (did,))  # fmt: skip
    conn.execute("set session_replication_role = origin")
    defs.approve(conn, did, "u_me", "SYNTHETIC: re-read the backtest a day later")
    sr = conn.execute("select * from solo_reviews where object_id = %s", (did,)).fetchone()
    assert sr["object_type"] == "signal_definition" and sr["actor"] == "u_me"
    assert sr["approved_at"] - sr["submitted_at"] >= timedelta(hours=24)
    st = conn.execute(
        "select status from signal_definitions where signal_definition_id = %s", (did,)
    ).fetchone()
    assert st["status"] == "approved"
