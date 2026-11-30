"""DP 3.14 Phase 3 acceptance: the clauses no earlier test covered on its own (docs/acceptance/phase3.md).

- AC-21: with a model already live, a company-layer candidate that improves in training but degrades on the holdout
  can be neither submitted nor approved, and the live deployment stays exactly as it was.
- AC-31: a v1 account still reads evidence, the current explanation and scenarios (and scenario forecasts), but not
  restricted evidence and not direction probabilities.
- AC-55: the recalibrated calibration can only go through shadow; it cannot be approved or submitted straight away,
  and the live deployment does not change.
SYNTHETIC data (虚构).
"""

import psycopg
import pytest
from psycopg.types.json import Jsonb

from sr.eval.drift import check_drift
from sr.eval.evaluation import evaluate_candidate
from sr.ids import new_id
from sr.train import deploy
from sr.train.train import run_training
from tests.test_access_audience import _deploy, _published, _seen
from tests.test_back_office import after, frozen, synth_line
from tests.test_compliance import evidence
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import NVDA, SLOT
from tests.test_page_runs import as_user
from tests.test_training_admin import (
    AMD,
    NO_EVENTS,
    dataset,
    passing_evaluation,
    split_frame,
    two_company_frame,
)


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=314))


def _active(conn) -> list[dict]:  # type: ignore[no-untyped-def,type-arg]
    return [
        dict(r)
        for r in conn.execute("select * from model_deployments where state = 'active' order by 1").fetchall()
    ]


def test_ac21_failing_company_layer_keeps_the_live_deployment(conn, tmp_path) -> None:  # type: ignore[no-untyped-def]
    d = dataset(conn, split_frame(two_company_frame(True)), tmp_path, secs=(NVDA, AMD))
    live = run_training(conn, d, seed=6, out_dir=tmp_path, recipe="market_event_logit", event_times=NO_EVENTS)
    cand = run_training(
        conn, d, seed=6, out_dir=tmp_path, recipe="market_sector_company", event_times=NO_EVENTS
    )
    lid, cid = live.artifact_paths["model_version_id"], cand.artifact_paths["model_version_id"]
    dep = new_id("dep")
    conn.execute(
        """insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note,
               effective_at, audience, state) values (%s, 'regular_60m', '{}', %s, 'u_rev', 'SYNTHETIC live', now(), 'internal', 'active')""",
        (dep, lid),
    )
    conn.execute("update model_versions set status = 'live' where model_version_id = %s", (lid,))
    before = _active(conn)
    ev = evaluate_candidate(conn, cid, lid, d, SLOT, include_shadow=False, event_times=NO_EVENTS)
    assert ev.gate.result == "fail" and "company_offset_holdout_not_improved" in ev.gate.failed_conditions
    deploy.enter_shadow(conn, cid, "u_res")
    with pytest.raises(psycopg.errors.Error, match="gate not passed"):
        deploy.submit(conn, cid, ev.evaluation_id, "u_res")
    with pytest.raises(psycopg.errors.Error, match="not waiting for approval"):
        deploy.approve(conn, cid, "u_rev", "SYNTHETIC: try anyway")
    assert _active(conn) == before and deploy.deployed_model(conn, "regular_60m") == lid
    st = conn.execute("select status from model_versions where model_version_id = %s", (cid,)).fetchone()[
        "status"
    ]
    assert st == "shadow"


def test_ac31_v1_reads_evidence_explanation_and_scenarios(conn, provider, doc_storage, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _, e_pub, ev_pub = evidence(
        conn, doc_storage, "fr-v1", "src_federal_register", "public", "policy:BIS:v1-1"
    )
    _, e_res, _ = evidence(
        conn, doc_storage, "leak-v1", "src_company_ir", "restricted_review", "policy:BIS:v1-2"
    )
    scen = [{"outcome": "license_confirmed", "label": "SYNTHETIC scenario", "evidence_direction": "unknown"}]
    conn.execute(
        """insert into event_analysis_versions (analysis_id, event_id, security_id, analysis_version, analysis_kind,
               analysis_as_of, evidence_ids, market_explanation, scenarios, prediction_readiness)
           values ('eav_v1', %s, %s, 1, 'flash', now(), %s, %s, %s, '{}')""",
        (ev_pub, NVDA, [e_pub], Jsonb({"status": "partial", "observed_facts": [], "possible_drivers": [], "counter_evidence": []}),
         Jsonb(scen)),
    )  # fmt: skip
    p = _published(conn, provider, tmp_path)
    d, m = p["regular_60m"], p["regular_60m_move"]
    # SYNTHETIC: the move forecast stands in for a scenario forecast (display tier scenario_only)
    conn.execute(
        "update predictions set display_tier = 'scenario_only' where prediction_id = %s",
        (m["prediction_id"],),
    )
    _deploy(
        conn, "regular_60m", d["model_version_id"], "selected_v2", [d["audience_slice"]], d["published_at"]
    )
    with as_user(conn, "v1", "viewer", "selected_v1"):
        ev = {r["evidence_id"] for r in conn.execute("select evidence_id from event_evidence").fetchall()}
        assert e_pub in ev and e_res not in ev
        a = conn.execute(
            "select scenarios, market_explanation from event_analysis_versions where analysis_id = 'eav_v1'"
        ).fetchone()
        assert a["scenarios"] == scen and a["market_explanation"]["status"] == "partial"
        assert conn.execute("select count(*) n from security_state_snapshots where snapshot_id = %s",
                            (d["snapshot_id"],)).fetchone()["n"] == 1  # fmt: skip
    assert _seen(conn, "v1", "viewer", "selected_v1", [d["prediction_id"], m["prediction_id"]]) == {
        m["prediction_id"]
    }
    assert _seen(conn, "v2", "viewer", "selected_v2", [d["prediction_id"]]) == {
        d["prediction_id"]
    }  # slice passed at v2


def test_ac55_recalibration_cannot_skip_shadow(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    line = synth_line(conn, provider, tmp_path)
    dep = new_id("dep")
    conn.execute(
        """insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note,
               effective_at, audience, state) values (%s, 'regular_60m', '{}', %s, 'u_rev', 'SYNTHETIC live', now(), 'internal', 'active')""",
        (dep, line["model"]),
    )
    conn.execute("update model_versions set status = 'live' where model_version_id = %s", (line["model"],))
    before, rows = _active(conn), frozen(conn)
    d = check_drift(conn, "regular_60m", after(line["days"]), out_dir=tmp_path)
    rid = d.recalibration_model_version_id
    assert d.result == "drift" and rid
    with pytest.raises(psycopg.errors.Error, match="not waiting for approval"):
        deploy.approve(conn, rid, "u_rev", "SYNTHETIC: straight to live")
    ev = passing_evaluation(
        conn, rid, line["model"]
    )  # even a passing evaluation needs 20 settled shadow sessions
    with pytest.raises(psycopg.errors.Error, match="shadow_days_lt_20"):
        deploy.submit(conn, rid, ev, "u_res")
    assert _active(conn) == before and frozen(conn) == rows
    assert (
        conn.execute("select status from model_versions where model_version_id = %s", (rid,)).fetchone()[
            "status"
        ]
        == "shadow"
    )
