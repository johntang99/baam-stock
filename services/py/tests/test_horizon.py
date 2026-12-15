"""Phase 5 mid-horizon forecasts (contract-1.0; DP 5.01-5.09; AC-62..AC-68; roadmap-0.3 §1; OQ-75).
SYNTHETIC data (虚构): a seeded daily-bar generator with a deliberately strong mean-reverting relative component, so
the end-to-end test passes the gate deterministically (a realistic weak signal gives a CI that includes 0, which the
gate refuses — test_ac66_horizon_gate_rules)."""

import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg
import pytest

from sr.calendar import get_calendar
from sr.calendar.calendar import ET
from sr.config import load
from sr.eval.compare import Comparison
from sr.eval.rollups import refresh_rollups
from sr.evidence.sources.transport import ArchiveTransport
from sr.horizon import labels as lb
from sr.horizon.bars import SyntheticDailyBars, ingest_bars, load_bars, with_index
from sr.horizon.dataset import build_dataset, build_frame
from sr.horizon.evaluate import apply_horizon_gate, evaluate, thin
from sr.horizon.features import publish_at, row_features
from sr.horizon.forecast import publish_session
from sr.horizon.fundamentals import CompanyFactsSource, fundamental_features, ingest_fundamentals, load_pit
from sr.horizon.scorecard import scorecard
from sr.horizon.settle import settle
from sr.horizon.train import train
from sr.jobs.scheduler import enqueue_horizon
from sr.timeguard import LookaheadError
from sr.train import deploy

NVDA = "sec_nvda"
PILOTS = ["sec_nvda", "sec_amd", "sec_avgo", "sec_mu"]  # pooled, as the pilots are in production
PEERS = [f"sec_{t.lower()}" for t in load("benchmarks")["semis_peer_v1"]["constituents"] if t != "NVDA"]
START, END = date(2016, 1, 4), date(2026, 12, 31)
AS_OF = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)  # dataset time: bars after it are not available yet
SETTLE_AT = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)  # after the 12-10 close bar
PUB_DAY = date(2026, 12, 2)  # basket version v1 is in force from 2026-11-26
W = {p: 1 / len(PEERS) for p in PEERS}
SPLIT_DAY = date(2026, 12, 7)  # NVDA 2-for-1 inside the 12-03 -> 12-10 close_5d window (SYNTHETIC)


def source(split: bool = False, seed: int = 3) -> SyntheticDailyBars:
    return SyntheticDailyBars([NVDA, *PEERS], START, END, seed=seed, signal=6.0,
                              splits={(NVDA, SPLIT_DAY): 2.0} if split else None)  # fmt: skip


@pytest.fixture(scope="module")
def bars() -> pd.DataFrame:
    return with_index(source().bars([NVDA, *PEERS], START, END))


# ---------------------------------------------------------------- AC-62 windows (no DB)
def test_ac62_windows_follow_official_closes_and_the_calendar() -> None:
    wed = publish_at(date(2026, 12, 2))  # 16:30 ET
    w1 = lb.window_for(wed, 1)
    assert (w1.start.session_date, w1.end.session_date) == (date(2026, 12, 3), date(2026, 12, 4))
    w5 = lb.window_for(wed, 5)
    assert w5.end.session_date == date(2026, 12, 10)
    # published before the close: the window starts at that day's close
    noon = datetime(2026, 12, 2, 12, 0, tzinfo=ET)
    assert lb.window_for(noon, 1).start.session_date == date(2026, 12, 2)
    # Thanksgiving week: Thu closed, Fri a half day (13:00 ET close)
    w = lb.window_for(publish_at(date(2026, 11, 25)), 1)
    assert w.start.session_date == date(2026, 11, 27) and w.end.session_date == date(2026, 11, 30)
    assert w.start_at.astimezone(ET).hour == 13
    after = [x.session_date for x in get_calendar().open_sessions(date(2026, 11, 28), date(2027, 1, 31))]
    assert (
        lb.window_for(publish_at(date(2026, 11, 25)), 20).end.session_date == after[19]
    )  # 20 closes after 11-27
    assert lb.sessions_of("close_20d") == 20 and load("horizon")["signal_targets"] == ["close_1d", "close_5d"]


def test_ac63_a_split_inside_the_window_is_not_a_drop() -> None:
    plain = with_index(source().bars([NVDA, *PEERS], date(2026, 10, 1), END))
    split = with_index(source(split=True).bars([NVDA, *PEERS], date(2026, 10, 1), END))
    raw = split[(split["security_id"] == NVDA)].set_index("session_date")["close"]
    assert raw[SPLIT_DAY] < raw[date(2026, 12, 4)] * 0.6  # the raw close halves on the ex-date
    a = lb.relative_pp(lb.index_table(plain), NVDA, W, date(2026, 12, 3), date(2026, 12, 10))
    b = lb.relative_pp(lb.index_table(split), NVDA, W, date(2026, 12, 3), date(2026, 12, 10))
    assert a is not None and b is not None and b[2] == pytest.approx(a[2], abs=1e-6)


def test_sigma_features_and_fundamentals_refuse_lookahead(bars) -> None:  # type: ignore[no-untyped-def]
    idx = lb.index_table(bars)
    real = lb.realised(idx, NVDA, W, 5)
    t = publish_at(date(2026, 6, 1))
    with pytest.raises(LookaheadError):
        lb.sigma_h(real[["end_at", "relative_pp"]], t, 5)  # windows ending after t
    ok = real[pd.to_datetime(real["end_at"], utc=True) <= t]
    assert lb.sigma_h(ok[["end_at", "relative_pp"]], t, 5).sigma_hat_pp is not None
    facts = pd.DataFrame([{"security_id": NVDA, "metric": "revenue_q", "fiscal_period": "x", "period_end": date(2026, 4, 26),
                           "value": 1.0, "filed_at": t, "available_at": t + timedelta(hours=1)}])  # fmt: skip
    with pytest.raises(LookaheadError):
        fundamental_features(facts, NVDA, t)
    assert np.isnan(row_features(NVDA, t, facts, None)["f_revenue_yoy"])  # filtered out, not used
    ev = pd.DataFrame(
        {
            "security_id": [NVDA, NVDA],
            "event_id": ["a", "b"],
            "known_at": [t - timedelta(days=1), t + timedelta(days=1)],
        }
    )
    assert row_features(NVDA, t, facts.iloc[:0], ev)["f_event_count_5d"] == 1.0
    # changing bars after D never changes D's features
    d = date(2025, 6, 2)
    f1 = build_frame(bars[bars["session_date"] <= date(2025, 9, 1)], {NVDA: W}, "close_5d", AS_OF)
    later = bars.copy()
    later.loc[later["session_date"] > d, "tr_index"] *= 1.7
    later.loc[later["session_date"] > d, "day_ret"] += 0.05
    f2 = build_frame(later[later["session_date"] <= date(2025, 9, 1)], {NVDA: W}, "close_5d", AS_OF)
    cols = [c for c in f1.columns if c.startswith("f_")]
    a, b = f1[f1["session_date"] == d][cols].iloc[0], f2[f2["session_date"] == d][cols].iloc[0]
    pd.testing.assert_series_equal(a, b)


def test_ac65_dataset_splits_embargo_and_non_overlapping_rows(bars) -> None:  # type: ignore[no-untyped-def]
    f = build_frame(bars, {NVDA: W}, "close_5d", AS_OF)
    kept = f[f["exclusion"].isna()]
    assert kept.loc[kept["split"] == "holdout", "session_date"].nunique() == 504  # >= 2 years
    assert (f["exclusion"] == "embargo").sum() == 3 * 6  # k + 1 sessions before each later split
    assert (f["exclusion"] == "window_not_ended").sum() == 6  # the last origins
    days = sorted(
        f.loc[f["exclusion"].isna() | (f["exclusion"] == "embargo"), "session_date"]
    )  # labelled days
    prim = kept[kept["primary"]]
    assert {days.index(x) % 5 for x in prim["session_date"]} == {0}  # one window every 5 sessions
    one = build_frame(bars, {NVDA: W}, "close_1d", AS_OF)
    assert one.loc[one["exclusion"].isna(), "primary"].all()  # 1-session windows never overlap
    rows = pd.DataFrame({"security_id": [NVDA] * 12, "session_date": [str(x) for x in days[:12]]})
    assert len(thin(rows, 5)) == 3 and len(thin(rows, 1)) == 12


def _comp(brier_hi: float, bss_lo: float, n_common: int = 400) -> Comparison:
    m = {"brier": {"ci95": [-0.05, brier_hi]}, "coverage": {"candidate": 0.9, "comparator": 0.9},
         "brier_skill_score": {"candidate_ci95": [bss_lo, 0.1]}}  # fmt: skip
    return Comparison("close_20d", "holdout", {"n_eligible": n_common, "n_candidate": n_common, "n_comparator": n_common,
                      "n_common": n_common}, m, 24, 0, {}, {}, {})  # fmt: skip


def test_ac66_horizon_gate_rules() -> None:
    rows = pd.DataFrame({"cand_p": [[0.4, 0.3, 0.3]] * 25, "comp_p": [[0.3, 0.4, 0.3]] * 25,
                         "window_start_key": [f"d{i}" for i in range(25)]})  # fmt: skip
    g = apply_horizon_gate(_comp(-0.01, 0.01), rows, 504, 0)
    assert g.result == "inconclusive" and g.failed_conditions == [
        "independent_windows_lt_30"
    ]  # close_20d: ~12 a year
    g = apply_horizon_gate(_comp(0.01, -0.02), rows, 400, 0)
    assert g.result == "fail" and set(g.failed_conditions) == {
        "holdout_sessions_lt_504",
        "brier_ci_upper_not_below_0",
        "bss_ci_lower_not_above_0",
    }
    rows40 = pd.DataFrame(
        {
            "cand_p": [[0.4, 0.3, 0.3]] * 40,
            "comp_p": [[0.3, 0.4, 0.3]] * 40,
            "window_start_key": [f"d{i}" for i in range(40)],
        }
    )
    c = _comp(-0.01, 0.01)
    c2 = Comparison(c.target_id, "holdout+shadow", c.common_coverage, c.metrics, 24, 0, {}, {}, {})
    g = apply_horizon_gate(c2, rows40, 504, 40)
    assert (
        g.result == "fail"
        and g.failed_conditions == ["shadow_days_lt_63"]
        and g.meta["shadow_sessions_min"] == 63
    )
    assert apply_horizon_gate(c, rows40, 504, 0).result == "pass"


# ---------------------------------------------------------------- DB
def companyfacts(tmp_path, entries: list[dict]) -> ArchiveTransport:  # type: ignore[no-untyped-def,type-arg]
    doc = {
        "cik": 9999101,
        "entityName": "SYNTHETIC",
        "facts": {"us-gaap": {"Revenues": {"units": {"USD": entries}}}},
    }
    p = tmp_path / "data.sec.gov/api/xbrl/companyfacts/CIK0009999101.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc))
    return ArchiveTransport(tmp_path)


def test_ac64_fundamentals_are_point_in_time(conn, tmp_path) -> None:  # type: ignore[no-untyped-def]
    q = lambda s, e, v, accn, filed, fy, fp, form="10-Q": {"start": s, "end": e, "val": v, "accn": accn, "fy": fy, "fp": fp,  # noqa: E731
                                                            "form": form, "filed": filed}  # fmt: skip
    entries = [q("2025-07-28", "2025-10-26", 100.0, "a-2025q3", "2025-11-19", 2026, "Q3"),
               q("2026-07-27", "2026-10-25", 150.0, "a-2026q3", "2026-11-20", 2027, "Q3"),
               q("2025-07-28", "2025-10-26", 100.0, "a-2026q3", "2026-11-20", 2027, "Q3"),     # comparative, same value
               q("2025-07-28", "2025-10-26", 104.0, "a-2026q3-amend", "2026-12-01", 2027, "Q3"),  # restated
               q("2025-02-01", "2025-10-26", 300.0, "a-2025q3", "2025-11-19", 2026, "Q3"),     # 9-month YTD: skipped
               ]  # fmt: skip
    rows = CompanyFactsSource(companyfacts(tmp_path, entries)).fetch(9999101, NVDA)
    assert {r["metric"] for r in rows} == {"revenue_q"} and len(rows) == 4
    n = ingest_fundamentals(conn, rows)
    assert n == {"inserted": 2, "restatements": 1, "unchanged": 1}
    on_day = datetime(2026, 11, 20, 16, 30, tzinfo=ET)  # the 16:30 forecast of the filing day: not yet usable
    f = load_pit(conn, [NVDA], on_day)
    assert set(f["value"]) == {100.0}
    nxt = load_pit(conn, [NVDA], datetime(2026, 11, 21, 9, 0, tzinfo=ET))
    assert fundamental_features(nxt, NVDA, datetime(2026, 11, 21, 9, 0, tzinfo=ET))[
        "revenue_yoy"
    ] == pytest.approx(0.5)
    later = load_pit(conn, [NVDA], datetime(2026, 12, 2, tzinfo=ET))
    assert fundamental_features(later, NVDA, datetime(2026, 12, 2, tzinfo=ET))[
        "revenue_yoy"
    ] == pytest.approx(150 / 104 - 1)
    r = conn.execute(
        "select restates_fundamental_id from fundamental_snapshots where accession = 'a-2026q3-amend'"
    ).fetchone()
    assert r["restates_fundamental_id"] is not None
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update fundamental_snapshots set value = 1")


def test_daily_bars_are_append_only_with_corrections(conn) -> None:  # type: ignore[no-untyped-def]
    f = source().bars([NVDA], date(2026, 11, 2), date(2026, 11, 6))
    assert ingest_bars(conn, f, "src_fixture_synthetic") == {"inserted": 5, "corrected": 0, "unchanged": 0}
    assert ingest_bars(conn, f, "src_fixture_synthetic") == {"inserted": 0, "corrected": 0, "unchanged": 5}
    fix = f.copy()
    fix.loc[fix.index[-1], "close"] = float(fix["close"].iloc[-1]) + 1.0
    fix.loc[fix.index[-1], "received_at"] = datetime(2026, 11, 9, 12, tzinfo=UTC)
    fix.loc[fix.index[-1], "available_at"] = datetime(2026, 11, 9, 12, tzinfo=UTC)
    assert ingest_bars(conn, fix, "src_fixture_synthetic")["corrected"] == 1
    before = load_bars(conn, [NVDA], date(2026, 11, 2), date(2026, 11, 6), datetime(2026, 11, 8, tzinfo=UTC))
    after = load_bars(conn, [NVDA], date(2026, 11, 2), date(2026, 11, 6), datetime(2026, 11, 10, tzinfo=UTC))
    assert (
        before["close"].iloc[-1] + 1.0 == pytest.approx(after["close"].iloc[-1])
        and after["bar_version"].iloc[-1] == 2
    )
    assert load_bars(
        conn, [NVDA], date(2026, 11, 2), date(2026, 11, 6), datetime(2026, 11, 4, 20, tzinfo=UTC)
    )["session_date"].max() == date(2026, 11, 3)
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update daily_bars set close = 1")


@pytest.fixture
def loaded(conn):  # type: ignore[no-untyped-def]
    src = source(split=True)
    ingest_bars(conn, src.bars([NVDA, *PEERS], START, END), src.source_id)
    return src


def test_ac68_dataset_train_evaluate_publish_settle(conn, loaded, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ds = build_dataset(conn, PILOTS, "close_5d", START, END, AS_OF, out_dir=tmp_path)
    assert ds.row["availability_check_passed"] and ds.row["target_id"] == "close_5d"
    assert {s["name"] for s in ds.row["splits"]} == {"train", "calibration", "validation", "holdout"}
    t = train(conn, ds.dataset_version_id, out_dir=tmp_path)
    assert train(conn, ds.dataset_version_id, out_dir=tmp_path).reused  # same inputs, same run
    hold = {m.metric: m for m in t.metrics if m.subset == "holdout"}
    assert (
        hold["n_effective"].value > 90 and hold["brier_skill_score"].value > 0
    )  # the synthetic signal is found
    ev = evaluate(
        conn,
        t.model_version_id,
        t.baseline_model_version_id,
        ds.dataset_version_id,
        AS_OF,
        include_shadow=False,
    )
    assert (
        ev.gate.meta["holdout_sessions"] == 504 and ev.gate.meta["n_independent_windows"] > 90
    )  # distinct window starts
    assert ev.gate.result == "pass", ev.gate.failed_conditions
    row = conn.execute(
        "select * from model_evaluations where evaluation_id = %s", (ev.evaluation_id,)
    ).fetchone()
    assert row["gate_config_version"] == "horizon-0.1" and row["metrics"]["gate"]["shadow_sessions_min"] == 63
    # 16:30 forecasts for 12-02: a candidate model is never shown to viewers (internal until approved and opened)
    pub = publish_session(conn, NVDA, PUB_DAY)
    preds = {r["target_row_id"]: dict(r) for r in conn.execute(
        "select * from predictions where prediction_id = any(%s)", (pub.prediction_ids,)).fetchall()}  # fmt: skip
    assert set(preds) == {
        "tgt_close_5d_v1"
    }  # close_1d / close_20d have no model yet: no forecast row (nothing to lock)
    p5 = preds["tgt_close_5d_v1"]
    assert (
        p5["display_tier"] == "internal_shadow"
        and p5["schedule_version"] == "sched-0.2"
        and p5["schedule_slot_id"] == "s1630_horizon"
    )
    assert (
        p5["target_end_at"] == lb.window_for(p5["published_at"], 5).end_at
        and p5["locked"]["sigma_model_version"] == "sigma-h-0.1"
    )
    assert (
        p5["status"] == "published"
        and abs(sum(p5["probabilities"].values()) - 1) < 1e-6
        and p5["interval"]["quantiles"]["p90"] > 0
    )
    assert publish_session(conn, NVDA, PUB_DAY).prediction_ids == pub.prediction_ids  # idempotent
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update predictions set probabilities = '{\"outperform\": 1, \"flat\": 0, \"underperform\": 0}' where prediction_id = %s",
                     (p5["prediction_id"],))  # fmt: skip
    # settlement: window 12-03 close -> 12-10 close, a 2-for-1 split on 12-07 inside it
    early = settle(conn, p5["prediction_id"], datetime(2026, 12, 9, 23, tzinfo=UTC))
    assert early.status == "not_due"
    s = settle(conn, p5["prediction_id"], SETTLE_AT)
    assert s.status == "settled" and "split" in s.row["reason_text"]
    plain = with_index(source().bars([NVDA, *PEERS], date(2026, 10, 1), END))
    exp = lb.relative_pp(lb.index_table(plain), NVDA, W, date(2026, 12, 3), date(2026, 12, 10))
    assert float(s.row["relative_return_pp"]) == pytest.approx(exp[2], abs=1e-6)  # the split is not a drop
    assert s.row["outcome_class"] == lb.classify(exp[2], float(p5["threshold_pp"])) and s.row[
        "start_quote_id"
    ].endswith("_20261203_oc")
    assert settle(conn, p5["prediction_id"], SETTLE_AT).status == "unchanged"
    q = conn.execute(
        "select price_type::text pt, adjustment_basis from reference_quotes where quote_id = %s",
        (s.row["end_quote_id"],),
    ).fetchone()
    assert q == {"pt": "official_close", "adjustment_basis": "raw_official_close"}
    # OQ-98: the scorecard puts the forecast next to its run's class_frequency baseline; rollups take horizon rows
    card = scorecard(conn, SETTLE_AT)
    (m,) = [x for x in card["models"] if x["target_id"] == "close_5d"]
    assert m["role"] == "primary" and m["n"] == 1 and m["verdict"] == "too few" and m["ci95"] is None
    assert m["brier"] == pytest.approx(float(s.row["brier"]), abs=1e-4) and m["brier_baseline"] is not None
    assert scorecard(conn, SETTLE_AT - timedelta(days=2))["models"] == []  # not settled yet as of then
    assert refresh_rollups(conn, SETTLE_AT) > 0
    r = conn.execute(
        """select n_settled, brier from forecast_accuracy_rollups where security_id = %s and target_id = 'close_5d'
              and group_key = 'all' and "window" = 'since_live'""",
        (NVDA,),
    ).fetchone()
    assert r["n_settled"] == 1 and r["brier"] is None  # counts only below 30 settled


def test_horizon_calibration_method_follows_config(conn, loaded, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """OQ-98: new horizon models use the configured calibrator (platt); isotonic stays available; others refuse."""
    ds = build_dataset(conn, [NVDA], "close_5d", START, END, AS_OF, out_dir=tmp_path)

    def method(seed: int) -> str:
        t = train(conn, ds.dataset_version_id, seed=seed, out_dir=tmp_path)
        path = conn.execute("select coefficients_path from model_versions where model_version_id = %s",
                            (t.model_version_id,)).fetchone()["coefficients_path"]  # fmt: skip
        return str(json.loads(open(path).read())["calibrator"]["method"])

    assert load("horizon")["model"]["calibration"] == "platt" and method(1) == "platt"
    monkeypatch.setitem(load("horizon")["model"], "calibration", "isotonic")
    monkeypatch.setitem(
        load("train")["calibration"], "isotonic_min_rows", 0
    )  # one security: few calibration rows
    assert method(2) == "isotonic"
    monkeypatch.setitem(load("horizon")["model"], "calibration", "magic")
    with pytest.raises(ValueError, match="isotonic or platt"):
        train(conn, ds.dataset_version_id, seed=3, out_dir=tmp_path)


def test_shadow_and_submission_need_three_months(conn, loaded, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ds = build_dataset(conn, [NVDA], "close_5d", START, END, AS_OF, out_dir=tmp_path)
    live = train(conn, ds.dataset_version_id, out_dir=tmp_path)
    cand = train(conn, ds.dataset_version_id, seed=99, out_dir=tmp_path)
    deploy.enter_shadow(conn, cand.model_version_id, "u_res")
    pub = publish_session(conn, NVDA, PUB_DAY, targets=["close_5d"])
    assert len(pub.prediction_ids) == 1 and len(pub.shadow_prediction_ids) == 1
    sp = conn.execute(
        "select * from predictions where prediction_id = %s", (pub.shadow_prediction_ids[0],)
    ).fetchone()
    assert (
        sp["shadow_of_prediction_id"] == pub.prediction_ids[0]
        and not sp["is_primary"]
        and sp["display_tier"] == "internal_shadow"
    )
    for pid in (*pub.prediction_ids, *pub.shadow_prediction_ids):
        settle(conn, pid, SETTLE_AT)
    ev = evaluate(conn, cand.model_version_id, live.model_version_id, ds.dataset_version_id, SETTLE_AT)
    assert "shadow" in ev.comparison.eval_subset and "shadow_days_lt_63" in ev.gate.failed_conditions
    with pytest.raises(psycopg.errors.Error, match="shadow_days_lt_63|gate not passed"):
        deploy.submit(conn, cand.model_version_id, ev.evaluation_id, "u_res")


def test_ac67_off_by_default_and_never_turned_on_by_itself(conn, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setitem(
        load("horizon"), "enabled", False
    )  # the switch off (a person turned it on 2026-12-02)
    assert enqueue_horizon(conn, date(2026, 12, 2), [NVDA]) == []
    from sr.cli import main

    assert main(["horizon", "publish", "--date", "2026-12-02"]) == 2
    monkeypatch.setitem(load("horizon"), "enabled", True)  # a person turned it on (test only)
    out = enqueue_horizon(conn, date(2026, 12, 2), [NVDA])
    jobs = conn.execute("select job_type::text t, run_after from jobs order by 1").fetchall()
    assert len(out) == 2 and {j["t"] for j in jobs} == {"horizon_publish", "horizon_settle"}
    close = get_calendar().session(date(2026, 12, 2)).close_at
    assert min(j["run_after"] for j in jobs) == close + timedelta(minutes=30)


# ---------------------------------------------------------------- mv-0.1 move-size shadow model (OQ-100)
def _quarterly_calendar(path) -> pd.DataFrame:  # type: ignore[no-untyped-def]
    """SYNTHETIC (虚构) NVDA earnings releases: the Wednesday nearest each quarter's day 50, 16:20 ET."""
    rows, d = [], date(2015, 2, 18)
    while d < date(2026, 12, 31):
        rows.append({"security_id": NVDA, "ticker": "NVDA", "accession": f"syn-{d}", "form": "8-K", "items": "2.02",
                     "accepted_at": pd.Timestamp(f"{d} 16:20", tz=ET).tz_convert("UTC"),
                     "known_at": pd.Timestamp(f"{d} 16:20", tz=ET).tz_convert("UTC"), "category": "earnings"})  # fmt: skip
        d += timedelta(days=91)
    f = pd.DataFrame(rows)
    f.to_parquet(path)
    return f


def test_move_model_shadow_interval_next_to_the_sigma_h_reference(
    conn, loaded, tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from sr.evidence import filings
    from sr.evidence.filings import event_times_from_calendar
    from sr.horizon import move

    cal_path = tmp_path / "filing_calendar.parquet"
    times = event_times_from_calendar(_quarterly_calendar(cal_path))
    vix = SyntheticDailyBars(["sec_vix"], START, END, seed=11)
    ingest_bars(conn, vix.bars(["sec_vix"], START, END), vix.source_id)
    ds = build_dataset(conn, [NVDA], "close_5d", START, END, AS_OF, out_dir=tmp_path, earnings_times=times)
    live = train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2")
    monkeypatch.setattr(filings, "calendar_path", lambda: tmp_path / "missing.parquet")
    with pytest.raises(FileNotFoundError, match="filing calendar"):
        train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2", move_model=True)
    monkeypatch.setattr(filings, "calendar_path", lambda: cal_path)
    t = train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2", move_model=True)
    assert t.model_version_id != live.model_version_id  # the move model is part of the config hash
    groups = {(m.subset, m.group_key, m.metric) for m in t.metrics}
    assert ("holdout", "interval:mv-0.1", "pinball_loss") in groups and (
        "holdout",
        "interval:sigma_h",
        "interval_coverage",
    ) in groups
    path = conn.execute("select coefficients_path from model_versions where model_version_id = %s",
                        (t.model_version_id,)).fetchone()["coefficients_path"]  # fmt: skip
    mm = json.loads(open(path).read())["move_model"]
    assert (
        mm["version"] == "mv-0.1"
        and len(mm["beta"]) == 1 + len(move.INPUTS)
        and mm["multipliers"]["p10"] < 0 < mm["multipliers"]["p90"]
    )
    deploy.enter_shadow(conn, t.model_version_id, "u_res")
    pub = publish_session(conn, NVDA, PUB_DAY, targets=["close_5d"])
    (prim,) = conn.execute(
        "select * from predictions where prediction_id = any(%s)", (pub.prediction_ids,)
    ).fetchall()
    (sh,) = conn.execute(
        "select * from predictions where prediction_id = any(%s)", (pub.shadow_prediction_ids,)
    ).fetchall()
    assert (
        "method" not in prim["interval"] or prim["interval"]["method"] == "sigma_h_multipliers"
    )  # primary unchanged
    iv = sh["interval"]
    assert (
        iv["method"] == "mv-0.1"
        and iv["validated"] is False
        and sh["locked"]["move_model_version"] == "mv-0.1"
    )
    assert iv["quantiles"]["p10"] < iv["quantiles"]["p50"] < iv["quantiles"]["p90"]
    ref = iv["reference"]["quantiles"]
    assert ref["p90"] == pytest.approx(
        prim["interval"]["quantiles"]["p90"], rel=0.05
    )  # same sigma-h, similar multipliers
    assert (
        sh["probabilities"] == prim["probabilities"]
    )  # same direction model (same dataset, seed, calibrator)
    for pid in (prim["prediction_id"], sh["prediction_id"]):
        settle(conn, pid, SETTLE_AT)
    rows = {r["role"]: r for r in scorecard(conn, SETTLE_AT)["intervals"] if r["target_id"] == "close_5d"}
    assert (
        rows["shadow"]["method"] == "mv-0.1"
        and rows["shadow"]["verdict"] == "too few"
        and "diff_vs_sigma_h" in rows["shadow"]
    )
    assert rows["primary"]["n"] == 1 and "diff_vs_sigma_h" not in rows["primary"]
    # a missing input (stale VIX) gives no interval, never an imputed one
    x = pd.DataFrame([{"f_rel_vol_20d": 1.0, "f_own_vol_20d": 2.0, "f_vix_level": float("nan"),
                       "f_earn_exp_in_window": 0.0, "f_earn_tonight": 0.0, "f_earn_sessions_since": 30.0}])  # fmt: skip
    assert move.quantiles(mm, x, np.asarray([1.5])) == [None]


# ---------------------------------------------------------------- fr-0.1 flat from the move model, shadow only (OQ-114)
def test_flat_probability_and_with_flat_no_db() -> None:
    from sr.horizon import move

    fm = {"version": "fr-0.1", "abs_z_quantiles": list(np.linspace(0.0, 3.0, 201))}  # |z| uniform on [0, 3]
    band = np.asarray([1.0, 1.0, 1.0, 1.0])
    pf = move.flat_probability(fm, band, np.asarray([0.5, 1.0, 2.0, np.nan]))
    assert pf[:3].tolist() == pytest.approx([2 / 3, 1 / 3, 1 / 6], abs=1e-9)  # narrower range -> more flat
    assert np.isnan(pf[3])  # a missing scale is never imputed
    assert move.flat_probability(fm, np.asarray([10.0]), np.asarray([1.0]))[0] == 1.0
    p = np.asarray([[0.5, 0.2, 0.3], [0.1, 0.3, 0.6]])
    q = move.with_flat(p, np.asarray([0.4, 0.1]), 0.0)
    assert q.sum(axis=1) == pytest.approx([1.0, 1.0])
    assert q[:, 1].tolist() == pytest.approx([0.4, 0.1])
    assert (q[:, 0] / q[:, 2]).tolist() == pytest.approx(
        (p[:, 0] / p[:, 2]).tolist()
    )  # out / under ratio kept
    assert move.with_flat(p, np.asarray([0.0, 1.0]), 0.01).min() >= 0.0099  # the calibrator's floor


def test_flat_from_range_shadow_only(conn, loaded, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from sr.evidence import filings
    from sr.evidence.filings import event_times_from_calendar
    from sr.horizon import move
    from sr.horizon.forecast import primary_model

    cal_path = tmp_path / "filing_calendar.parquet"
    times = event_times_from_calendar(_quarterly_calendar(cal_path))
    monkeypatch.setattr(filings, "calendar_path", lambda: cal_path)
    vix = SyntheticDailyBars(["sec_vix"], START, END, seed=11)
    ingest_bars(conn, vix.bars(["sec_vix"], START, END), vix.source_id)
    ds = build_dataset(conn, [NVDA], "close_5d", START, END, AS_OF, out_dir=tmp_path, earnings_times=times)
    live = train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2")
    with pytest.raises(ValueError, match="needs move_model"):
        train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2", flat_from_range=True)
    mv_only = train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2", move_model=True)
    t = train(conn, ds.dataset_version_id, out_dir=tmp_path, feature_set="hz-0.2", move_model=True,
              flat_from_range=True)  # fmt: skip
    assert t.model_version_id not in (
        live.model_version_id,
        mv_only.model_version_id,
    )  # part of the config hash
    row = conn.execute("select hyperparams, coefficients_path from model_versions where model_version_id = %s",
                       (t.model_version_id,)).fetchone()  # fmt: skip
    assert row["hyperparams"]["flat_model"] == "fr-0.1" and row["hyperparams"]["move_model"] == "mv-0.1"
    fm = json.loads(open(row["coefficients_path"]).read())["flat_model"]
    grid = np.asarray(fm["abs_z_quantiles"])
    assert (
        len(grid) == load("horizon")["flat_model"]["grid_points"]
        and (np.diff(grid) >= 0).all()
        and grid[0] >= 0
    )
    assert fm["n_calibration"] >= load("horizon")["flat_model"]["min_calibration_rows"]
    # newest non-shadow candidate, yet never the primary: the live model stays primary until shadow
    deploy.enter_shadow(conn, mv_only.model_version_id, "u_res")
    assert primary_model(conn, "close_5d") == live.model_version_id
    deploy.enter_shadow(conn, t.model_version_id, "u_res")
    pub = publish_session(conn, NVDA, PUB_DAY, targets=["close_5d"])
    (prim,) = conn.execute("select * from predictions where prediction_id = any(%s)",
                           (pub.prediction_ids,)).fetchall()  # fmt: skip
    sh = {r["locked"]["model_version_id"]: r for r in conn.execute(
        "select * from predictions where prediction_id = any(%s)", (pub.shadow_prediction_ids,)).fetchall()}  # fmt: skip
    fr, mvp = sh[t.model_version_id], sh[mv_only.model_version_id]
    assert mvp["probabilities"] == prim["probabilities"]  # old models unaffected
    pp, fp = prim["probabilities"], fr["probabilities"]
    assert sum(fp.values()) == pytest.approx(1.0, abs=1e-6) and fr["status"] == "published"
    assert fp["outperform"] / fp["underperform"] == pytest.approx(
        pp["outperform"] / pp["underperform"], rel=1e-3
    )
    mm = json.loads(open(row["coefficients_path"]).read())["move_model"]
    width = (fr["interval"]["quantiles"]["p90"] - fr["interval"]["quantiles"]["p10"]) / (
        mm["multipliers"]["p90"] - mm["multipliers"]["p10"]
    )  # the move-model scale behind this forecast
    expect = move.flat_probability(fm, np.asarray([fr["threshold_pp"]]), np.asarray([width]))[0]
    assert fp["flat"] == pytest.approx(expect, abs=2e-3)
    assert fr["interval"]["method"] == "mv-0.1"
