"""DP 3.01-3.07 training back office: dataset diff, candidate families, three parameter layers, paired evaluation
and gate, live shadow, approval / deployment / rollback (AC-19..AC-22; D-21, D-36; OQ-72). SYNTHETIC data (虚构)."""

import json
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import pandas as pd
import psycopg
import pytest
from psycopg.types.json import Jsonb

from sr.calendar.calendar import et_to_utc
from sr.eval.compare import compare_direction, compare_move
from sr.eval.evaluation import evaluate_candidate, shadow_rows, write_evaluation
from sr.eval.gate import apply_gate
from sr.features.event_feats import add_event_features, event_features
from sr.forecast.run import load_models
from sr.ids import new_id
from sr.labels.thresholds import classify
from sr.pipeline.orchestrator import run_pipeline
from sr.settle.settle import settle
from sr.timeguard import LookaheadError
from sr.train import dataset as ds
from sr.train import deploy
from sr.train.candidates import augment
from sr.train.dataset_diff import diff_datasets, diff_frames
from sr.train.models.hierarchical import fit_layers, group_columns, with_groups
from sr.train.models.market_event import with_events
from sr.train.train import run_training, train_and_evaluate
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import NVDA, SLOT, evaluated
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx
from tests.test_train import CAL, END, START, synthetic_frame

AMD = "sec_amd"
TARGETS = ["regular_60m", "regular_60m_move"]
NO_EVENTS = pd.DataFrame(columns=["security_id", "event_id", "known_at"])


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=21))


def days() -> list[date]:
    return [s.session_date for s in CAL.open_sessions(START, END)]


def split_frame(f: pd.DataFrame) -> pd.DataFrame:
    out, _ = ds.assign_splits(f, days())
    return out


def dataset(conn, frame: pd.DataFrame, tmp_path, secs=(NVDA,)) -> str:  # type: ignore[no-untyped-def]
    r = ds.build_dataset(
        conn,
        None,
        list(secs),
        START,
        END,
        out_dir=tmp_path,
        rows=frame.drop(columns=["split"], errors="ignore"),
    )
    return r.dataset_version_id


# ---------------------------------------------------------------- 3.01 dataset diff
def test_dataset_diff_counts_each_kind() -> None:
    a = synthetic_frame(per_day=6)
    b = a.copy()
    b = b.drop(index=b.index[:5])  # removed
    extra = a.iloc[:4].copy()
    extra["security_id"] = AMD  # added (same times, another security)
    b = pd.concat([b, extra], ignore_index=True)
    i = b.index[10:13]
    b.loc[i, "relative_return_pp"] = b.loc[i, "relative_return_pp"] + 5.0  # corrected
    b.loc[i, "label"] = [classify(float(x), 0.15) for x in b.loc[i, "relative_return_pp"]]
    b.loc[b.index[20:24], "exclusion"] = "no_sync_start_quote"  # filtered
    a.loc[a.index[30:32], "exclusion"] = "news_time_unknown"  # excluded in A, kept in B -> unfiltered
    counts, by_reason, samples = diff_frames(a, b)
    assert counts["added"] == 4 and counts["removed"] == 5
    assert counts["corrected"] == 3 and counts["filtered"] == 4 and counts["unfiltered"] == 2
    assert sum(counts.values()) == len(
        set(map(tuple, a[["security_id", "sample_ts"]].values))
        | set(map(tuple, b[["security_id", "sample_ts"]].values))
    )
    assert by_reason["no_sync_start_quote"] == {"base": 0, "new": 4, "newly_filtered": 4}
    assert by_reason["news_time_unknown"]["base"] == 2
    kinds = {s["kind"] for s in samples}
    assert kinds == {"added", "removed", "corrected", "filtered", "unfiltered"}
    assert any("relative_return_pp" in s.get("fields", []) for s in samples if s["kind"] == "corrected")


def test_dataset_diff_is_stored_once(conn, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = synthetic_frame(per_day=6)
    d1 = dataset(conn, split_frame(f), tmp_path)
    g = f.copy()
    g.loc[g.index[:7], "exclusion"] = "no_sync_end_quote"
    d2 = dataset(conn, split_frame(g), tmp_path)
    r = diff_datasets(conn, d1, d2)
    assert r.counts["filtered"] == 7 and not r.reused
    again = diff_datasets(conn, d1, d2)
    assert again.reused and again.diff_id == r.diff_id
    with pytest.raises(psycopg.errors.RaiseException, match="IMMUTABLE"):
        conn.execute("update training_dataset_diffs set samples = '[]' where diff_id = %s", (r.diff_id,))


# ---------------------------------------------------------------- 3.02 event features and candidates
def test_event_features_refuse_lookahead_and_are_point_in_time() -> None:
    t = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    with pytest.raises(LookaheadError):
        event_features([t + timedelta(minutes=1)], t)
    times = pd.DataFrame([{"security_id": NVDA, "event_id": "evt_x", "known_at": t}])
    rows = pd.DataFrame(
        {"security_id": [NVDA] * 3, "sample_ts": [t - timedelta(minutes=5), t, t + timedelta(hours=80)]}
    )
    out = add_event_features(rows, times)
    assert list(out["f_event_active"]) == [0.0, 1.0, 0.0]  # before it was known / at once / after 72 h
    assert list(out["f_event_count_72h"]) == [0.0, 1.0, 0.0]
    assert out["f_event_log_minutes_since"].iloc[2] < out["f_event_log_minutes_since"].iloc[0]


def event_frame(seed: int = 5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """SYNTHETIC: on every 4th session an event becomes known at 10:30 ET and the stock then outperforms."""
    f = synthetic_frame(seed=seed, per_day=24, signal=0.3)
    times = []
    for k, d in enumerate(days()):
        if k % 4 == 0:
            known = et_to_utc(d, time(10, 30))
            times.append({"security_id": NVDA, "event_id": f"evt_syn_{k}", "known_at": known})
            m = (f["session_date"] == d) & (pd.to_datetime(f["sample_ts"], utc=True) >= known)
            f.loc[m, "relative_return_pp"] += 1.2
    f["label"] = [
        classify(float(r), float(t)) for r, t in zip(f["relative_return_pp"], f["threshold_pp"], strict=True)
    ]
    return f, pd.DataFrame(times)


def test_market_event_logit_uses_events_and_beats_market_logit() -> None:
    f, times = event_frame()
    f = split_frame(f)
    base = train_and_evaluate(f, seed=3)
    ev = train_and_evaluate(f, seed=3, recipe="market_event_logit", event_times=times)
    gb = train_and_evaluate(f, seed=3, recipe="gbdt_direction", event_times=times)
    assert ev.model.family == "market_event_logit" and "event_active" in ev.model.features
    assert gb.model.family == "gbdt"

    def brier(out, subset="validation"):  # type: ignore[no-untyped-def]
        return next(
            m.value for m in out.metrics if (m.subset, m.metric, m.group_key) == (subset, "brier", "all")
        )

    assert brier(ev) < brier(base)  # the event effect is only visible to the event model
    from sr.train.train import add_derived, design

    k = with_events(add_derived(f[f["exclusion"].isna()]), times)
    p = ev.model.proba(design(k, ev.model.features))
    on = k["f_event_active"].to_numpy() > 0
    assert p[on, 0].mean() > p[~on, 0].mean() + 0.05  # a known event (72 h window) pushes towards outperform


def test_candidate_runs_register_family_layers_and_load(conn, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f, times = event_frame()
    d = dataset(conn, split_frame(f), tmp_path)
    ids = {}
    for recipe in ("market_event_logit", "gbdt_direction", "market_sector_company"):
        r = run_training(conn, d, seed=4, out_dir=tmp_path, recipe=recipe, event_times=times)
        ids[recipe] = r.artifact_paths["model_version_id"]
        again = run_training(conn, d, seed=4, out_dir=tmp_path, recipe=recipe, event_times=times)
        assert again.reused and again.training_run_id == r.training_run_id
    rows = {
        r["model_version_id"]: r
        for r in conn.execute(
            "select * from model_versions where model_version_id = any(%s)", (list(ids.values()),)
        ).fetchall()
    }
    assert (
        rows[ids["market_event_logit"]]["model_family"],
        rows[ids["market_event_logit"]]["param_layers"],
    ) == ("market_event_logit", "market")
    assert rows[ids["gbdt_direction"]]["model_family"] == "gbdt"
    h = rows[ids["market_sector_company"]]
    assert h["param_layers"] == "market_sector_company" and h["scope"]["securities"] == [NVDA]
    assert "grp_company_sec_nvda" in h["param_summary"]["offsets"]
    # every family loads for inference with a move model (the registered move model of any run)
    move = run_training(conn, dataset_move(conn, tmp_path), seed=1, out_dir=tmp_path).artifact_paths[
        "move_quantile_model_version_id"
    ]
    for mid in ids.values():
        m = load_models(conn, mid, move)
        assert m.direction_id == mid and m.class_frequency


def dataset_move(conn, tmp_path) -> str:  # type: ignore[no-untyped-def]
    from tests import test_move_models as tmm

    mf = tmm.move_frame()
    return ds.build_dataset(conn, None, [NVDA], tmm.START, tmm.END, target_id="regular_60m_move", out_dir=tmp_path,
                            rows=mf.drop(columns=["split"])).dataset_version_id  # fmt: skip


# ---------------------------------------------------------------- 3.03 three layers
def two_company_frame(reverse_in_holdout: bool, effect: float = 0.9) -> pd.DataFrame:
    """SYNTHETIC: AMD outperforms by `effect` pp in train (+calibration/validation); in the holdout the sign flips."""
    split_of, _ = ds.split_days(days())
    a = synthetic_frame(seed=8, per_day=12, signal=0.4)
    b = synthetic_frame(seed=9, per_day=12, signal=0.4)
    b["security_id"] = AMD
    b["benchmark_version_id"] = "bmv_semis_peer_ex_amd_v1"
    sign = np.where(
        [split_of.get(d) == "holdout" and reverse_in_holdout for d in b["session_date"]], -1.0, 1.0
    )
    b["relative_return_pp"] = b["relative_return_pp"] + effect * sign
    f = pd.concat([a, b], ignore_index=True)
    f["label"] = [
        classify(float(r), float(t)) for r, t in zip(f["relative_return_pp"], f["threshold_pp"], strict=True)
    ]
    return f


def test_company_offsets_shrink_and_unseen_company_uses_market_sector_only() -> None:
    f = with_events(split_frame(two_company_frame(False)), NO_EVENTS)
    m = fit_layers(f, "market_sector_company", 1)
    assert group_columns(f, "market_sector_company") == [
        "grp_sector_semiconductors",
        f"grp_company_{AMD}",
        f"grp_company_{NVDA}",
    ]
    j = m.features.index(f"grp_company_{AMD}")
    off = np.asarray(m.coef)[:, j] / np.asarray(m.stds)[j]
    assert off[0] > off[2]  # AMD's offset points to outperform
    # stronger shrinkage (smaller scale) pulls the offset towards 0
    import sr.train.models.hierarchical as hz

    cfg = hz.load("train_candidates")
    orig = cfg["hierarchical"]["company_scale"]
    try:
        hz.load = lambda name: (
            {**cfg, "hierarchical": {**cfg["hierarchical"], "company_scale": 0.02}}
            if name == "train_candidates"
            else __import__("sr.config", fromlist=["load"]).load(name)
        )  # type: ignore[assignment]
        m2 = fit_layers(f, "market_sector_company", 1)
    finally:
        hz.load = __import__("sr.config", fromlist=["load"]).load
    off2 = np.asarray(m2.coef)[:, j] / np.asarray(m2.stds)[j]
    assert abs(off2[0] - off2[2]) < abs(off[0] - off[2]) and orig == 0.25
    # a security the model never saw: its company indicators are all 0 -> market + sector layers only
    new = f[f["security_id"] == NVDA].head(3).assign(security_id="sec_tsm")
    x = augment(new, m.features, NO_EVENTS)
    assert x[[f"f_grp_company_{AMD}", f"f_grp_company_{NVDA}"]].to_numpy().sum() == 0
    assert x["f_grp_sector_semiconductors"].tolist() == [1.0, 1.0, 1.0]
    assert with_groups(new, ["grp_sector_semiconductors"])["f_grp_sector_semiconductors"].sum() == 3


def test_ac21_company_layer_improves_in_training_but_fails_the_gate(conn, tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = split_frame(two_company_frame(True))
    d = dataset(conn, f, tmp_path, secs=(NVDA, AMD))
    comp = run_training(conn, d, seed=6, out_dir=tmp_path, recipe="market_event_logit", event_times=NO_EVENTS)
    cand = run_training(
        conn, d, seed=6, out_dir=tmp_path, recipe="market_sector_company", event_times=NO_EVENTS
    )

    def train_brier(r):  # type: ignore[no-untyped-def]
        return next(
            m.value
            for m in r.metrics
            if (m.subset, m.metric, m.group_key) == ("train", "brier", f"security:{AMD}")
        )

    assert train_brier(cand) < train_brier(comp)  # the company offset helps where it was fitted
    cid, kid = cand.artifact_paths["model_version_id"], comp.artifact_paths["model_version_id"]
    ev = evaluate_candidate(conn, cid, kid, d, SLOT, include_shadow=False, event_times=NO_EVENTS)
    assert ev.gate.result == "fail"
    assert "company_offset_holdout_not_improved" in ev.gate.failed_conditions
    assert "brier_ci_upper_not_below_0" in ev.gate.failed_conditions
    assert ev.comparison.groups[f"security:{AMD}"]["brier_paired_diff"] > 0  # worse on AMD in the holdout
    deploy.enter_shadow(conn, cid, "u_res")
    with pytest.raises(psycopg.errors.Error, match="gate not passed"):
        deploy.submit(conn, cid, ev.evaluation_id, "u_res")
    assert deploy.deployed_model(conn, "regular_60m") is None  # nothing deployed; the old state stays


# ---------------------------------------------------------------- 3.04 comparison and gate
def fictional_rows(n_days: int = 41, seed: int = 1) -> pd.DataFrame:
    """S3 §8.4 / DC §8.3 SYNTHETIC case: 200 eligible, comparator 180, candidate 100, common 100 (41 days)."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(200):
        y = ["outperform", "flat", "underperform"][int(rng.integers(0, 3))]
        base = np.array([0.33, 0.34, 0.33])
        lean = (
            0.10
            * np.eye(3)[["outperform", "flat", "underperform"].index(y)]
            * (1 if rng.random() < 0.6 else -1)
        )
        comp = np.clip(base + lean, 0.01, None)
        cand = np.clip(base + lean * 1.05 + rng.normal(0, 0.02, 3), 0.01, None)
        rows.append({
            "key": f"k{i}", "security_id": NVDA if i % 2 else AMD, "session_date": str(date(2026, 7, 1) + timedelta(days=i % n_days)),
            "subset": "holdout", "label": y,
            "cand_p": list(cand / cand.sum()) if i < 100 else None,
            "comp_p": list(comp / comp.sum()) if i < 180 else None,
        })  # fmt: skip
    return pd.DataFrame(rows)


def test_ac19_fictional_case_fails_and_lists_the_coverage_drop() -> None:
    comp = compare_direction(fictional_rows(), 7, {"outperform": 0.34, "flat": 0.31, "underperform": 0.35})
    assert comp.common_coverage == {
        "n_eligible": 200,
        "n_candidate": 100,
        "n_comparator": 180,
        "n_common": 100,
    }
    assert comp.metrics["coverage"] == {"candidate": 0.5, "comparator": 0.9}
    assert comp.n_independent_days == 41
    lo, hi = comp.metrics["brier"]["ci95"]
    assert lo < 0 < hi  # the Brier difference is not significant on the common rows
    g = apply_gate(comp)
    assert g.result == "fail"
    assert {"coverage_drop_gt_10pp", "brier_ci_upper_not_below_0", "holdout_days_lt_60"} <= set(
        g.failed_conditions
    )
    assert set(comp.metrics) >= {
        "hit_rate",
        "brier",
        "log_loss",
        "brier_skill_score",
        "calibration",
        "confusion",
        "groups",
    }
    conf = comp.metrics["confusion"]["candidate"]
    assert sum(sum(r.values()) for r in conf.values()) == 100


def test_macro_shock_minutes_apart_counts_one_cluster() -> None:
    r = fictional_rows()
    r["cand_p"], r["comp_p"] = r["comp_p"], r["comp_p"]
    r = r[r["comp_p"].notna()].reset_index(drop=True)
    r["event_cluster"] = None
    r.loc[r["security_id"] == NVDA, "event_cluster"] = "evc:evt_a"
    r.loc[r["security_id"] == AMD, "event_cluster"] = "evc:evt_b"
    t = datetime(2026, 7, 1, 18, 0, tzinfo=UTC)
    close = compare_direction(r, 1, {"outperform": 0.34, "flat": 0.31, "underperform": 0.35},
                              {"evc:evt_a": t, "evc:evt_b": t + timedelta(minutes=4)})  # fmt: skip
    apart = compare_direction(r, 1, {"outperform": 0.34, "flat": 0.31, "underperform": 0.35},
                              {"evc:evt_a": t, "evc:evt_b": t + timedelta(hours=3)})  # fmt: skip
    assert close.n_event_clusters == 1 and apart.n_event_clusters == 2


def test_move_comparison_reports_width_and_flags_too_wide() -> None:
    rng = np.random.default_rng(3)
    rows = []
    for i in range(120):
        y = abs(float(rng.normal(0, 0.5)))
        har = {"p50": 0.34, "p80": 0.64, "p90": 0.82}
        rows.append({"key": f"m{i}", "security_id": NVDA, "session_date": str(date(2026, 8, 1) + timedelta(days=i % 30)),
                     "subset": "holdout", "label_value": y, "cand_q": {k: v * 1.4 for k, v in har.items()},
                     "comp_q": har, "har_q": har})  # fmt: skip
    c = compare_move(pd.DataFrame(rows), 2)
    assert c.metrics["interval_width_p80"]["candidate"] > c.metrics["interval_width_p80"]["comparator"]
    assert 0 <= c.metrics["interval_coverage_p80"]["candidate"] <= 1
    assert c.metrics["interval_width_vs_har"]["too_wide"] is True
    assert apply_gate(c).result == "fail"


# ---------------------------------------------------------------- 3.05 shadow + 3.06 lifecycle
def train_candidate(conn, tmp_path, seed: int = 2, recipe: str = "market_event_logit") -> str:  # type: ignore[no-untyped-def]
    d = conn.execute(
        "select dataset_version_id from training_dataset_versions where target_id = 'regular_60m' order by created_at desc limit 1"
    ).fetchone()["dataset_version_id"]
    return run_training(
        conn, d, seed=seed, out_dir=tmp_path, recipe=recipe, event_times=NO_EVENTS
    ).artifact_paths["model_version_id"]


def settle_all(conn, provider, ids: list[str]) -> None:  # type: ignore[no-untyped-def]
    q = evaluated(provider, conn, SLOT, SLOT + timedelta(minutes=62))
    for pid in ids:
        settle(conn, pid, q, SLOT + timedelta(minutes=62))


def shadow_line(conn, provider, tmp_path):  # type: ignore[no-untyped-def]
    """Live models from ctx (undeployed) + a market_event_logit candidate in shadow; one slot run, both settled."""
    c = ctx(conn, provider, tmp_path)
    cand = train_candidate(conn, tmp_path)
    deploy.enter_shadow(conn, cand, "u_res")
    res = run_pipeline(conn, [NVDA], TARGETS, "replay", SLOT, c)
    return c, cand, res


def test_ac20_shadow_forecast_same_point_hidden_until_settled(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    c, cand, res = shadow_line(conn, provider, tmp_path)
    sh = res.outputs["shadow_prediction_ids"]
    assert len(sh) == 1 and len(res.outputs["prediction_ids"]) == 2  # shadow ids are not the run's forecasts
    p = conn.execute(
        "select p.*, r.model_version_id from predictions p join prediction_runs r using (run_id) where prediction_id = %s",
        (sh[0],),
    ).fetchone()
    lp = conn.execute(
        "select * from predictions where prediction_id = %s", (p["shadow_of_prediction_id"],)
    ).fetchone()
    assert p["model_version_id"] == cand and not p["is_primary"] and p["display_tier"] == "internal_shadow"
    assert lp["target_row_id"] == p["target_row_id"] == "tgt_regular_60m_v1"
    assert (p["published_at"], p["sampling_rule"], p["schedule_slot_id"]) == (
        lp["published_at"],
        lp["sampling_rule"],
        lp["schedule_slot_id"],
    )
    with as_user(conn, "v1", "viewer"):
        assert (
            conn.execute(
                "select count(*) as n from predictions where prediction_id = %s", (sh[0],)
            ).fetchone()["n"]
            == 0
        )
    with as_user(conn, "r1", "researcher"):
        assert (
            conn.execute(
                "select count(*) as n from predictions where prediction_id = %s", (sh[0],)
            ).fetchone()["n"]
            == 1
        )
    # not scoreable before its window ended and it was settled
    assert shadow_rows(conn, cand, "regular_60m", SLOT + timedelta(minutes=30)).empty
    settle_all(conn, provider, [sh[0], lp["prediction_id"]])
    a, b = (
        conn.execute("select t0_quote_id, status from predictions where prediction_id = %s", (x,)).fetchone()
        for x in (sh[0], lp["prediction_id"])
    )
    assert (
        a["t0_quote_id"] == b["t0_quote_id"] and a["status"] == b["status"] == "settled"
    )  # same start quote
    assert shadow_rows(
        conn, cand, "regular_60m", SLOT + timedelta(minutes=50)
    ).empty  # window not over yet at 10:50
    rows = shadow_rows(conn, cand, "regular_60m", SLOT + timedelta(minutes=62))
    assert len(rows) == 1 and rows["cand_p"].iloc[0] is not None
    with as_user(conn, "r1", "researcher"):
        assert (
            conn.execute(
                "select count(*) as n from shadow_scored where model_version_id = %s", (cand,)
            ).fetchone()["n"]
            == 1
        )
    # fewer than 20 shadow sessions: the gate fails and the database refuses a submission
    ev = evaluate_candidate(
        conn, cand, lp_model(conn, lp["prediction_id"]), None, SLOT + timedelta(minutes=62)
    )
    assert ev.comparison.eval_subset == "shadow" and "shadow_days_lt_20" in ev.gate.failed_conditions
    passing = passing_evaluation(conn, cand, lp_model(conn, lp["prediction_id"]))
    with pytest.raises(psycopg.errors.Error, match="shadow_days_lt_20: 1 settled shadow sessions"):
        deploy.submit(conn, cand, passing, "u_res")


def lp_model(conn, pid: str) -> str:  # type: ignore[no-untyped-def]
    return conn.execute(
        "select r.model_version_id from predictions p join prediction_runs r using (run_id) where p.prediction_id = %s",
        (pid,),
    ).fetchone()["model_version_id"]


def passing_evaluation(conn, cand: str, comp: str, shadow_days: int = 20) -> str:  # type: ignore[no-untyped-def]
    """A real comparison on SYNTHETIC rows where the candidate is clearly better: 60 holdout + `shadow_days` days."""
    rng = np.random.default_rng(11)
    rows = []
    for subset, nd in (("holdout", 60), ("shadow", shadow_days)):
        for i in range(nd * 4):
            k = int(rng.integers(0, 3))
            y = ["outperform", "flat", "underperform"][k]
            good = np.full(3, 0.15)
            good[k] = 0.7
            rows.append({"key": f"{subset}{i}", "security_id": NVDA, "session_date": str(date(2026, 1, 5) + timedelta(days=i % nd + (0 if subset == "holdout" else 200))),
                         "subset": subset, "label": y, "cand_p": list(good), "comp_p": [1 / 3, 1 / 3, 1 / 3]})  # fmt: skip
    cmp_ = compare_direction(
        pd.DataFrame(rows), 5, {"outperform": 1 / 3, "flat": 1 / 3, "underperform": 1 / 3}
    )
    g = apply_gate(cmp_)
    assert g.result == "pass", g.failed_conditions
    return write_evaluation(conn, cand, comp, cmp_, g)


def clone_sessions(conn, pid: str, n: int, start: int = 1, **pred_over) -> list[str]:  # type: ignore[no-untyped-def]
    """SYNTHETIC: copies a settled forecast (its snapshot, run and settlement) onto `n` further session dates
    (`start` .. `start + n - 1` days later)."""
    p = dict(conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone())
    r = dict(conn.execute("select * from prediction_runs where run_id = %s", (p["run_id"],)).fetchone())
    sn = dict(
        conn.execute(
            "select * from security_state_snapshots where snapshot_id = %s", (r["snapshot_id"],)
        ).fetchone()
    )
    st = dict(
        conn.execute(
            "select * from prediction_settlements where prediction_id = %s and is_reporting_version", (pid,)
        ).fetchone()
    )
    out = []
    for i in range(start, start + n):

        def shift(row: dict, i: int = i) -> dict:  # type: ignore[type-arg]
            return {
                k: v + timedelta(days=i) if isinstance(v, (datetime, date)) else v for k, v in row.items()
            }

        s2 = shift(sn) | {
            "snapshot_id": new_id("snap"),
            "dedupe_key": f"{sn['dedupe_key']}|clone{i}|{new_id('x')}",
        }
        r2 = shift(r) | {
            "run_id": new_id("run"),
            "snapshot_id": s2["snapshot_id"],
            "idempotency_key": f"{r['idempotency_key']}|clone{i}|{new_id('x')}",
        }
        p2 = shift(p) | {"prediction_id": new_id("pred"), "run_id": r2["run_id"]} | pred_over
        if "model_version_id" in pred_over:
            r2["model_version_id"] = pred_over["model_version_id"]
            p2.pop("model_version_id")
        st2 = shift(st) | {"settlement_id": new_id("stl"), "prediction_id": p2["prediction_id"]}
        if "_outcome" in pred_over:
            st2["outcome_class"] = pred_over["_outcome"]
            p2.pop("_outcome")
        for table, row in (
            ("security_state_snapshots", s2),
            ("prediction_runs", r2),
            ("predictions", p2),
            ("prediction_settlements", st2),
        ):
            js = {x["column_name"] for x in conn.execute(
                "select column_name from information_schema.columns where table_name = %s and data_type = 'jsonb'", (table,)).fetchall()}  # fmt: skip
            cols = list(row)
            vals = [Jsonb(v) if k in js and v is not None else v for k, v in row.items()]
            conn.execute(
                f"insert into {table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})", vals
            )
        out.append(p2["prediction_id"])
    return out


def test_ac20_ac22_approve_then_rollback_after_injected_regression(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    c, cand, res = shadow_line(conn, provider, tmp_path)
    live_model = c.models.direction_id
    sh = res.outputs["shadow_prediction_ids"][0]
    lp = conn.execute(
        "select shadow_of_prediction_id from predictions where prediction_id = %s", (sh,)
    ).fetchone()["shadow_of_prediction_id"]
    settle_all(conn, provider, [sh, lp])
    clone_sessions(conn, sh, 19)  # SYNTHETIC: 20 settled shadow sessions in total
    ev = passing_evaluation(conn, cand, live_model)
    # roles: a viewer cannot submit, a researcher cannot approve, the submitter cannot approve their own model
    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        deploy.submit(conn, cand, ev, "u_view", role="viewer")
    deploy.submit(conn, cand, ev, "u_res")
    assert (
        conn.execute("select status from model_versions where model_version_id = %s", (cand,)).fetchone()[
            "status"
        ]
        == "pending_approval"
    )
    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        deploy.approve(conn, cand, "u_res2", "ok", role="researcher")
    with pytest.raises(psycopg.errors.Error, match="cannot approve their own"):
        deploy.approve(conn, cand, "u_res", "ok", role="reviewer")
    dep1 = deploy.approve(conn, cand, "u_rev", "holdout + 20 shadow sessions pass gate-0.1 (synthetic)")
    assert deploy.deployed_model(conn, "regular_60m") == cand
    # a second candidate goes live on top (so that a rollback has something to return to)
    cand2 = train_candidate(conn, tmp_path, seed=3)
    deploy.enter_shadow(conn, cand2, "u_res")
    clone_sessions(conn, sh, 20, model_version_id=cand2)
    deploy.submit(conn, cand2, passing_evaluation(conn, cand2, cand), "u_res")
    dep2 = deploy.approve(conn, cand2, "u_rev", "better on the common rows (synthetic)")
    d2 = deploy.active_deployment(conn, "regular_60m")
    assert d2["deployment_id"] == dep2 and d2["from_model_version_id"] == cand
    assert (
        conn.execute("select state from model_deployments where deployment_id = %s", (dep1,)).fetchone()[
            "state"
        ]
        == "superseded"
    )
    # injected regression: confident and wrong primary forecasts of the live model over 25 sessions (SYNTHETIC)
    wrong = {"outperform": 0.9, "flat": 0.05, "underperform": 0.05}
    injected = [x for _ in range(2) for x in clone_sessions(  # two forecasts per session
        conn, lp, 25, model_version_id=cand2, probabilities=wrong, predicted_class="outperform", is_primary=True,
        sampling_rule="event_first", _outcome="underperform")]  # fmt: skip
    chk = deploy.check_live_regression(conn, SLOT + timedelta(days=30))
    assert chk is not None and chk["status"] == "regression" and chk["ci95"][1] < 0
    al = conn.execute("select * from alerts where alert_id = %s", (chk["alert_id"],)).fetchone()
    assert (al["kind"], al["severity"], al["ref"]) == ("gate_regression", "critical", dep2)
    assert deploy.deployed_model(conn, "regular_60m") == cand2  # nothing rolls back on its own
    back = deploy.rollback(conn, dep2, "u_rev", "gate_regression alert: BSS below the baseline (synthetic)")
    assert deploy.deployed_model(conn, "regular_60m") == cand and back is not None
    st = {
        r["model_version_id"]: r["status"]
        for r in conn.execute(
            "select model_version_id, status from model_versions where model_version_id = any(%s)",
            ([cand, cand2],),
        ).fetchall()
    }
    assert st == {cand: "live", cand2: "rolled_back"}
    assert (
        conn.execute("select rollback_reason from model_deployments where deployment_id = %s", (dep2,))
        .fetchone()["rollback_reason"]
        .startswith("gate_regression")
    )
    # forecasts already published keep the model they were made with
    kept = conn.execute(
        "select distinct r.model_version_id from predictions p join prediction_runs r using (run_id) where p.prediction_id = any(%s)",
        (injected,),
    ).fetchall()
    assert [k["model_version_id"] for k in kept] == [cand2]
    with pytest.raises(psycopg.errors.RaiseException, match="IMMUTABLE"):
        conn.execute("update model_deployments set state = 'active' where deployment_id = %s", (dep2,))
    acts = [
        r["action"]
        for r in conn.execute(
            "select action from model_review_events where model_version_id = %s order by at, review_event_id",
            (cand2,),
        ).fetchall()
    ]
    assert acts[0] == "enter_shadow" and "approve" in acts and acts[-1] == "rollback"


def test_lifecycle_rules_and_read_policies(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    c = ctx(conn, provider, tmp_path)
    cand = train_candidate(conn, tmp_path)
    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        deploy.enter_shadow(conn, cand, "v", role="viewer")
    deploy.enter_shadow(conn, cand, "u_res")
    with pytest.raises(psycopg.errors.Error, match="only a candidate"):
        deploy.enter_shadow(conn, cand, "u_res")
    with pytest.raises(psycopg.errors.Error, match="reason is required"):
        deploy.reject(conn, cand, "u_rev", " ")
    ev = passing_evaluation(conn, cand, c.models.direction_id)
    with pytest.raises(psycopg.errors.Error, match="only a model in shadow"):
        deploy.submit(conn, c.models.direction_id, ev, "u_res")
    deploy.reject(conn, cand, "u_rev", "not better on the common rows (synthetic)")
    assert (
        conn.execute("select status from model_versions where model_version_id = %s", (cand,)).fetchone()[
            "status"
        ]
        == "rejected"
    )
    with as_user(conn, "v1", "viewer"):
        for t in (
            "model_evaluations",
            "model_deployments",
            "model_review_events",
            "training_dataset_diffs",
            "shadow_scored",
        ):
            assert conn.execute(f"select count(*) as n from {t}").fetchone()["n"] == 0, t
    with as_user(conn, "r1", "researcher"):
        assert conn.execute("select count(*) as n from model_evaluations").fetchone()["n"] == 1
        assert conn.execute("select count(*) as n from model_review_events").fetchone()["n"] == 2
    with pytest.raises(psycopg.errors.RaiseException, match="IMMUTABLE"):
        conn.execute("delete from model_evaluations where evaluation_id = %s", (ev,))
    e = conn.execute("select metrics from model_evaluations where evaluation_id = %s", (ev,)).fetchone()[
        "metrics"
    ]
    assert e["gate"]["shadow_sessions_min"] == 20 and json.dumps(e)  # the thresholds it was judged with


def test_solo_review_of_a_model_after_24_hours(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """OQ-82 (shadow phase): the submitter may approve their own model 24 h or more after submitting, recorded in
    solo_reviews; before that the database refuses. SYNTHETIC."""
    c, cand, res = shadow_line(conn, provider, tmp_path)
    sh = res.outputs["shadow_prediction_ids"][0]
    lp = conn.execute(
        "select shadow_of_prediction_id from predictions where prediction_id = %s", (sh,)
    ).fetchone()["shadow_of_prediction_id"]
    settle_all(conn, provider, [sh, lp])
    clone_sessions(conn, sh, 19)
    ev = passing_evaluation(conn, cand, c.models.direction_id)
    deploy.submit(conn, cand, ev, "u_me")
    with pytest.raises(psycopg.errors.Error, match="cannot approve their own model version yet"):
        deploy.approve(conn, cand, "u_me", "too soon", role="reviewer")
    conn.execute("set session_replication_role = replica")  # test-only time travel past the append-only guard
    conn.execute("update model_review_events set at = now() - interval '25 hours' "
                 "where model_version_id = %s and action = 'submit'", (cand,))  # fmt: skip
    conn.execute("set session_replication_role = origin")
    deploy.approve(conn, cand, "u_me", "SYNTHETIC: re-read the evaluation a day later", role="reviewer")
    assert deploy.deployed_model(conn, "regular_60m") == cand
    sr = conn.execute("select * from solo_reviews where object_id = %s", (cand,)).fetchone()
    assert sr["object_type"] == "model_version" and sr["actor"] == "u_me"
