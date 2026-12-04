"""DP 3.08-3.09 onboarding stages 6-8: training pool (market_sector_only), shadow counted for the new security, company
offset only after D-36, approval by a second person, then coverage (AC-33; D-35, D-36; OQ-73). TSM and MRVL go through
the whole flow. Everything here is SYNTHETIC (虚构): fictional SEC fixtures, synthetic quotes and dataset rows."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg
import pytest

from sr.calendar import get_calendar
from sr.forecast.run import tier
from sr.labels.thresholds import classify
from sr.marketdata.quote_rules import evaluate_quotes
from sr.onboarding import sources
from sr.onboarding.shadow_stage import onboarding_shadow_securities, security_shadow_sessions
from sr.onboarding.train_stage import TrainInputs, pool
from sr.onboarding.workflow import OnboardingContext, advance_onboarding
from sr.pipeline.orchestrator import run_pipeline
from sr.settle.settle import settle
from sr.snapshot.builder import benchmark_version
from sr.train import deploy
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import DAY, NVDA, SLOT, history
from tests.test_onboarding import NOW, SyntheticHistory, ctx, item, news, stage, worker
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx as run_ctx
from tests.test_train import synthetic_frame
from tests.test_training_admin import clone_sessions, passing_evaluation

TARGETS = ["regular_60m", "regular_60m_move"]
NO_EVENTS = pd.DataFrame(columns=["security_id", "event_id", "known_at"])
CAL = get_calendar()


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, "sec_tsm", *PEERS_ALL, *REFS], seed=21))


def pool_frame(securities: list[str]) -> pd.DataFrame:
    """SYNTHETIC dataset rows over ~700 sessions (holdout > 60 days): the relative return follows spy_ret_30m, a
    different input from the frame the live-line test model learnt (qqq_ret_30m), so the pool model beats it."""
    out = []
    for k, sec in enumerate(securities):
        f = synthetic_frame(
            seed=40 + k, per_day=3, signal=0.0, start=date(2024, 1, 2), end=date(2026, 11, 27)
        )
        rng = np.random.default_rng(90 + k)
        rel = 0.9 * f["f_spy_ret_30m"].to_numpy() + rng.normal(0, 0.5, len(f))
        f["security_id"] = sec
        f["relative_return_pp"] = rel
        f["label"] = [classify(float(r), float(t)) for r, t in zip(rel, f["threshold_pp"], strict=True)]
        f["benchmark_version_id"] = f"bmv_semis_peer_ex_{sec.removeprefix('sec_')}_v1"
        out.append(f)
    return pd.concat(out, ignore_index=True)


def to_training(conn, doc_storage, ticker: str) -> str:  # type: ignore[no-untyped-def]
    """Stages 1-5 on the fictional SEC fixture; the D-32 extraction gate (1.18 pending) waived by an admin."""
    sec = f"sec_{ticker.lower()}"
    # SYNTHETIC: the peer basket was configured before the replayed session (stage 3 reuses it)
    sources.basket(conn, sec, "semiconductor", datetime(2026, 10, 31, tzinfo=UTC))
    news(conn, doc_storage, f"co_{ticker.lower()}", n_known=10, n_day=0)
    hist = SyntheticHistory(date(2023, 6, 1), second_from=datetime(2025, 6, 1, tzinfo=UTC))
    with as_user(conn, "r1", "researcher"):
        oid = conn.execute("select * from create_onboarding(%s, 'batch2')", (ticker,)).fetchone()[
            "onboarding_id"
        ]
    w = worker(conn, ctx(doc_storage, hist))
    w.drain()
    draft = item(conn, oid, "profile")["detail"]["draft"]["profile"]
    with as_user(conn, "r1", "researcher"):
        conn.execute(
            "select approve_onboarding_profile(%s, %s::jsonb)", (oid, psycopg.types.json.Jsonb(draft))
        )
        conn.execute("select request_onboarding_advance(%s)", (oid,))
    w.drain()
    assert stage(conn, oid) == "blocked" and item(conn, oid, "llm_spotcheck")["status"] == "failed"
    with as_user(conn, "a1", "admin"):
        conn.execute(
            "select waive_onboarding_item(%s, 'llm_spotcheck', 'D-32 pending 1.18 (synthetic test)')", (oid,)
        )
    with as_user(conn, "r1", "researcher"):
        assert conn.execute("select unblock_onboarding(%s) as s", (oid,)).fetchone()["s"] == "data_validated"
    res = advance_onboarding(conn, oid, ctx(doc_storage, hist), "r1", NOW)
    assert res.stage_after == "training", res
    return oid


def octx(doc_storage, tmp_path, rows: pd.DataFrame) -> OnboardingContext:  # type: ignore[no-untyped-def]
    c = ctx(doc_storage)
    c.training = TrainInputs(rows=rows, event_times=NO_EVENTS, out_dir=tmp_path, seed=7)
    return c


def settle_sec(conn, provider, sec: str, ids: list[str]) -> None:  # type: ignore[no-untyped-def]
    _, w = benchmark_version(conn, sec, DAY)
    end = SLOT + timedelta(minutes=62)
    q = evaluate_quotes(provider.quotes_1s([sec, *w], SLOT - timedelta(minutes=25), end))
    q = q[q["received_at"] <= pd.Timestamp(end)].reset_index(drop=True)
    for pid in ids:
        settle(conn, pid, q, end)


def monitored(conn) -> list[str]:  # type: ignore[no-untyped-def]
    """What the market monitor page lists (apps/web summaries: coverage_tier pilot / batch2), read as a viewer."""
    with as_user(conn, "v1", "viewer"):
        return [r["security_id"] for r in conn.execute(
            "select security_id from securities where coverage_tier in ('pilot', 'batch2') order by 1").fetchall()]  # fmt: skip


def test_uncovered_security_forecasts_stay_internal() -> None:
    assert tier("live", public_security=True) == "validated_public"
    assert tier("live", public_security=False) == "internal_shadow"
    assert tier("candidate", public_security=True) == "internal_shadow"


def test_training_waits_without_market_data_and_pool_is_covered_plus_new(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    oid = to_training(conn, doc_storage, "TSM")
    assert pool(conn, "sec_tsm") == sorted(["sec_amd", "sec_avgo", "sec_mu", "sec_nvda", "sec_tsm"])
    res = advance_onboarding(conn, oid, ctx(doc_storage), "r1", NOW)  # no training inputs (D-13)
    assert res.outcome == "waiting" and "D-13" in res.notes[0] and stage(conn, oid) == "training"


@pytest.mark.parametrize("ticker", ["TSM", "MRVL"])
def test_ac33_new_company_training_to_active(conn, doc_storage, provider, tmp_path, ticker) -> None:  # type: ignore[no-untyped-def]
    sec = f"sec_{ticker.lower()}"
    assert sec not in monitored(conn)  # batch2 enters coverage only through onboarding
    c = run_ctx(conn, provider, tmp_path)  # the live line: a market-layer model (nothing deployed yet)
    live = c.models.direction_id
    oid = to_training(conn, doc_storage, ticker)

    # ---- stage 6: the pool trains market + sector layers; the company offset is only a candidate
    oc = octx(doc_storage, tmp_path, pool_frame([NVDA, sec]))
    res = advance_onboarding(conn, oid, oc, "r1", NOW)
    assert (res.stage_before, res.stage_after) == ("training", "shadow"), res
    r = conn.execute("select * from onboarding_requests where onboarding_id = %s", (oid,)).fetchone()
    ev = item(conn, oid, "model_eval")["detail"]
    sector, company = ev["models"]["market_sector"], ev["models"]["market_sector_company"]
    layers = {m["model_version_id"]: (m["param_layers"], m["status"]) for m in conn.execute(
        "select * from model_versions where model_version_id = any(%s)", ([sector, company],)).fetchall()}  # fmt: skip
    assert layers == {sector: ("market_sector", "shadow"), company: ("market_sector_company", "shadow")}
    assert r["param_policy"] == "market_sector_only" and r["model_version_id"] == sector
    assert r["dataset_version_id"] == item(conn, oid, "dataset")["detail"]["dataset_version_id"]
    assert ev["comparator"] == live and ev["gate_result"] == "pass"
    assert ev["company_score"]["n"] > 0  # results per company (security group of the evaluation)
    hold = conn.execute(
        "select * from model_evaluations where evaluation_id = %s", (ev["holdout_evaluation_id"],)
    ).fetchone()
    assert hold["eval_subset"] == "holdout" and hold["metrics"]["gate"]["holdout_days"] >= 60

    # ---- stage 7: the live line forecasts the new security internally; both models shadow it
    assert onboarding_shadow_securities(conn) == [sec]
    h = history()
    rc = replace(c, history=pd.concat([h, h.assign(security_id=sec)], ignore_index=True))
    run = run_pipeline(conn, [sec], TARGETS, "replay", SLOT, rc)
    lp_ids = run.outputs["prediction_ids"]
    shadows = run.outputs["shadow_prediction_ids"]
    lp = conn.execute(
        "select * from predictions p join prediction_targets t using (target_row_id) where prediction_id = any(%s) "
        "and t.target_id = 'regular_60m'",
        (lp_ids,),
    ).fetchone()
    assert lp is not None and lp["display_tier"] == "internal_shadow"  # not public before approval
    with as_user(conn, "v1", "viewer"):
        assert (
            conn.execute("select count(*) as n from predictions where security_id = %s", (sec,)).fetchone()[
                "n"
            ]
            == 0
        )
    by_model = {
        x["model_version_id"]: x["prediction_id"]
        for x in conn.execute(
            "select p.prediction_id, r.model_version_id from predictions p join prediction_runs r using (run_id) "
            "where p.prediction_id = any(%s)",
            (shadows,),
        ).fetchall()
    }
    assert set(by_model) == {sector, company}
    settle_sec(conn, provider, sec, [lp["prediction_id"], *by_model.values()])
    win = conn.execute(
        "select probabilities from predictions where prediction_id = %s", (by_model[sector],)
    ).fetchone()
    best = max(win["probabilities"], key=win["probabilities"].get)
    uniform = {"outperform": 1 / 3, "flat": 1 / 3, "underperform": 1 / 3}

    def add_days(first: int, n: int, security: str = sec) -> None:
        """SYNTHETIC sessions: the live forecast and both shadows copied `first` .. `first + n - 1` days away
        (earlier dates, so every window ended before the evaluation; sector right, company no better than chance,
        so the company offset cannot pass D-36)."""
        for i in range(first, first + n):
            lp_i = clone_sessions(conn, lp["prediction_id"], 1, start=i, _outcome=best, security_id=security)[
                0
            ]
            clone_sessions(conn, by_model[sector], 1, start=i, shadow_of_prediction_id=lp_i, _outcome=best,
                           security_id=security)  # fmt: skip
            clone_sessions(conn, by_model[company], 1, start=i, shadow_of_prediction_id=lp_i, _outcome=best,
                           probabilities=uniform, security_id=security)  # fmt: skip

    add_days(-18, 18)  # 19 sessions of the new security
    add_days(-45, 6, NVDA)  # other securities' shadow sessions do not count for the new one
    assert security_shadow_sessions(conn, sector, sec) == 19
    res = advance_onboarding(conn, oid, oc, "system", NOW)
    assert res.outcome == "waiting" and "19 / 20" in res.notes[0] and stage(conn, oid) == "shadow"
    assert item(conn, oid, "shadow_days")["detail"]["sessions"] == 19
    # the database refuses a submission before 20 sessions of THIS security, even with a passing evaluation
    with pytest.raises(
        psycopg.errors.Error, match=f"shadow_days_lt_20: 19 settled shadow sessions for {sec}"
    ):
        deploy.submit(conn, sector, passing_evaluation(conn, sector, live), "r1")

    add_days(-19, 1)  # the 20th
    res = advance_onboarding(conn, oid, oc, "system", NOW)
    assert res.outcome == "waiting" and "waiting for a reviewer" in res.notes[0], res
    ap = item(conn, oid, "approval")["detail"]
    assert ap["submitted_model_version_id"] == sector and ap["submitted_by"] == "r1"
    assert ap["param_policy"] == "market_sector_only" and ap["company_offset"]["enabled"] is False
    assert "company_offset_shadow_not_improved" in ap["company_offset"]["failed_conditions"]
    assert ap["company_score"]["n"] > 0
    st = {m["model_version_id"]: m["status"] for m in conn.execute(
        "select * from model_versions where model_version_id = any(%s)", ([sector, company],)).fetchall()}  # fmt: skip
    assert st == {sector: "pending_approval", company: "rejected"}  # company offset not enabled (D-36)
    assert sec not in monitored(conn)

    # ---- stage 8: a reviewer other than the requester approves; the security enters coverage
    with pytest.raises(psycopg.errors.Error, match="cannot approve their own"):
        deploy.approve(conn, sector, "r1", "ok", role="reviewer")
    deploy.approve(conn, sector, "u_rev", f"{ticker}: holdout + 20 shadow sessions pass gate-0.1 (synthetic)")
    res = advance_onboarding(conn, oid, oc, "system", NOW)
    assert res.stage_after == "active", res
    r = conn.execute("select * from onboarding_requests where onboarding_id = %s", (oid,)).fetchone()
    assert (r["stage"], r["approved_by"], r["param_policy"], r["model_version_id"]) == (
        "active", "u_rev", "market_sector_only", sector)  # fmt: skip
    assert all(i["status"] in ("done", "waived") for i in r["checklist"])
    assert deploy.deployed_model(conn, "regular_60m") == sector
    assert sec in monitored(conn)  # on the company monitor page now
    acts = {(a["action"], a["to_stage"]) for a in conn.execute(
        "select action, to_stage from onboarding_audit where onboarding_id = %s", (oid,)).fetchall()}  # fmt: skip
    assert {("stage_advanced", "shadow"), ("stage_advanced", "active"), ("item_status", "shadow")} <= acts


def test_peer_only_target_has_no_model_and_becomes_active(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    """A peer_only target (D-35 fallback) has no forecasts: stages 6-8 items are not applicable, no model is trained
    or approved, and the security gets the peer_only tier (never on the monitor page)."""
    sec = "sec_tsm"
    oid = to_training(conn, doc_storage, "TSM")
    conn.execute("update onboarding_requests set target_tier = 'peer_only' where onboarding_id = %s", (oid,))
    res = advance_onboarding(conn, oid, ctx(doc_storage), "r1", NOW)
    assert res.stage_after == "active"
    assert conn.execute("select coverage_tier from securities where security_id = %s", (sec,)).fetchone()[
        "coverage_tier"] == "peer_only"  # fmt: skip
    assert item(conn, oid, "approval")["detail"]["not_applicable"].startswith("target_tier peer_only")
