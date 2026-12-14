"""DP 3.10 staged access: visibility levels and slices, invitation-only accounts, assessments (AC-31; D-33; MP §12;
OQ-74). SYNTHETIC data (虚构)."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg
import pytest
from psycopg.types.json import Jsonb

from sr.config import load
from sr.eval import slices as sl
from sr.eval.audience import assess, bss_with_ci, judge_direction
from sr.ids import new_id
from sr.pipeline.orchestrator import run_pipeline
from sr.timeguard import LookaheadError
from sr.train import deploy
from tests.test_dataset import PEERS_ALL, REFS, FrameProvider, synthetic_quotes
from tests.test_forecast import NVDA, SLOT
from tests.test_page_runs import as_user
from tests.test_pipeline import ctx

TARGETS = ["regular_60m", "regular_60m_move"]
FREQ = {"outperform": 1 / 3, "flat": 1 / 3, "underperform": 1 / 3}


@pytest.fixture(scope="module")
def provider() -> FrameProvider:
    return FrameProvider(synthetic_quotes([NVDA, *PEERS_ALL, *REFS], seed=31))


# ---------------------------------------------------------------- slices and the v2 rule (no DB)
def test_slice_keys_time_buckets_and_news() -> None:
    et = lambda h, m: datetime(2026, 12, 1, h + 5, m, tzinfo=UTC)  # noqa: E731  (EST = UTC-5)
    assert sl.time_bucket(et(8, 30)) == "open"  # published before the open: the window starts at 09:30
    assert sl.time_bucket(et(10, 0)) == "open" and sl.time_bucket(et(11, 30)) == "midday"
    assert sl.time_bucket(et(14, 30)) == "late" and sl.time_bucket(et(16, 30)) == "late"
    t = et(10, 0)
    assert sl.slice_key(NVDA, t, False) == "sec_nvda|open|no_news"
    hours = float(load("train_candidates")["event_features"]["active_hours"])
    assert sl.has_news([t - timedelta(hours=hours - 1)], t)
    assert not sl.has_news([t - timedelta(hours=hours + 1)], t)
    assert not sl.has_news([t + timedelta(minutes=1)], t)  # known later: never counts
    ev = pd.DataFrame({"security_id": [NVDA], "event_id": ["ev_1"], "known_at": [t - timedelta(hours=1)]})
    assert sl.slice_for(NVDA, t, ev) == "sec_nvda|open|news" and sl.slice_for("sec_amd", t, ev).endswith(
        "no_news"
    )
    assert sl.parse("sec_nvda|late|news") == {"security_id": NVDA, "time_bucket": "late", "news": "news"}


def test_target_levels_match_the_database(conn) -> None:  # type: ignore[no-untyped-def]
    for target, level in load("gates/audience-0.1")["target_levels"].items():
        assert conn.execute("select audience_required(%s) as a", (target,)).fetchone()["a"] == level


def _rows(
    rng: np.random.Generator, n_days: int, per_day: int, slice_key: str, skill: float, start: int = 0
) -> pd.DataFrame:
    rows = []
    for d in range(n_days):
        for i in range(per_day):
            k = int(rng.integers(0, 3))
            p = np.full(3, (1 - skill) / 3)
            p[k] += skill
            rows.append({"key": f"{slice_key}{d}_{i}", "security_id": slice_key.split("|")[0],
                         "session_date": str(pd.Timestamp("2026-01-05") + pd.Timedelta(days=start + d)),
                         "slice": slice_key, "label": ["outperform", "flat", "underperform"][k], "p": list(p)})  # fmt: skip
    return pd.DataFrame(rows)


def test_v2_rule_opens_only_slices_better_than_class_frequency_in_both_parts() -> None:
    rng = np.random.default_rng(7)
    good, flat, small = "sec_nvda|open|news", "sec_nvda|midday|no_news", "sec_amd|late|news"
    hold = pd.concat(
        [_rows(rng, 60, 2, good, 0.5), _rows(rng, 60, 2, flat, 0.0), _rows(rng, 10, 1, small, 0.6)]
    )
    live = pd.concat([_rows(rng, 20, 3, good, 0.5, 200), _rows(rng, 20, 3, flat, 0.0, 200),
                      _rows(rng, 5, 1, small, 0.6, 200)])  # fmt: skip
    passing, results, failed = judge_direction(hold, live, FREQ, 3)
    by = {r["slice"]: r for r in results}
    assert passing == [good] and not failed
    assert by[good]["holdout"]["ci95"][0] > 0 and by[good]["live"]["ci95"][0] > 0
    assert any("bss_ci_lower_not_above" in w for w in by[flat]["failed_conditions"])
    assert by[small]["failed_conditions"] == ["holdout_rows_lt_30", "live_rows_lt_30"]  # n < 30: counts only
    # a slice that is good on the holdout but not live does not open
    live2 = pd.concat([_rows(rng, 20, 3, good, 0.0, 200)])
    p2, r2, _ = judge_direction(hold, live2, FREQ, 3)
    assert good not in p2 and any(
        w.startswith("live_bss") for w in {x["slice"]: x for x in r2}[good]["failed_conditions"]
    )
    # too few sessions overall: nothing opens
    p3, _, f3 = judge_direction(hold[hold["session_date"] < "2026-02-01"], live, FREQ, 3)
    assert p3 == [] and "holdout_sessions_lt_60" in f3
    assert bss_with_ci(hold.iloc[:0], FREQ, 1) == {"n": 0, "n_sessions": 0, "bss": None, "ci95": [None, None]}


# ---------------------------------------------------------------- AC-31 on the database
def _published(conn, provider, tmp_path):  # type: ignore[no-untyped-def]
    c = ctx(conn, provider, tmp_path)
    res = run_pipeline(conn, [NVDA], TARGETS, "replay", SLOT, c)
    ids = res.outputs["prediction_ids"]
    rows = {r["target_id"]: dict(r) for r in conn.execute(
        """select tg.target_id::text as target_id, p.prediction_id, p.audience_slice, p.published_at, r.model_version_id,
                  p.status, r.snapshot_id
             from predictions p join prediction_runs r using (run_id) join prediction_targets tg using (target_row_id)
            where p.prediction_id = any(%s)""", (ids,)).fetchall()}  # fmt: skip
    # SYNTHETIC: both models treated as approved (validated tier); levels are opened below
    conn.execute(
        "update predictions set display_tier = 'validated_public' where prediction_id = any(%s)", (ids,)
    )
    return rows


def _deploy(conn, target: str, model: str, audience: str, slices: list[str] | None, at: datetime) -> str:  # type: ignore[no-untyped-def]
    dep = new_id("dep")
    conn.execute(
        """insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note,
               effective_at, audience, slices, state)
           values (%s, %s::target_id, '{}', %s, 'u_rev', 'SYNTHETIC set-up', least(now(), %s) - interval '5 minutes',
                   %s::audience, %s, 'active')""",
        (dep, target, model, at, audience, Jsonb({"keys": slices}) if slices else None),
    )
    return dep


def _backdate(conn, dep: str, at: datetime, seconds: int) -> None:  # type: ignore[no-untyped-def]
    """SYNTHETIC set-up: set_audience takes effect at the database's real now(); once the real date passed the synthetic
    forecast day that is after the forecasts, so a re-opened level would not apply to them. Put the deployment
    `seconds` before them, keeping the order of the steps (deployments are immutable: the guard is bypassed for this
    one test-database statement only)."""
    with conn.transaction():
        conn.execute("set local session_replication_role = replica")
        conn.execute("update model_deployments set effective_at = %s - make_interval(secs => %s) where deployment_id = %s",
                     (at, seconds, dep))  # fmt: skip


def _seen(conn, user: str, role: str, audience: str | None, ids: list[str]) -> set[str]:  # type: ignore[no-untyped-def]
    with as_user(conn, user, role, audience):
        return {r["prediction_id"] for r in conn.execute(
            "select prediction_id from predictions where prediction_id = any(%s)", (ids,)).fetchall()}  # fmt: skip


def test_ac31_v1_reads_evidence_and_move_but_no_direction_off_passing_slices(
    conn, provider, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    p = _published(conn, provider, tmp_path)
    d, m = p["regular_60m"], p["regular_60m_move"]
    assert d["audience_slice"] == sl.slice_for(NVDA, d["published_at"], None) == "sec_nvda|open|no_news"
    assert m["audience_slice"] == d["audience_slice"]  # one key per snapshot
    ids = [d["prediction_id"], m["prediction_id"]]
    # nothing opened yet: viewers at any level see no validated forecast, researchers see both
    assert _seen(conn, "v1", "viewer", "selected_v3", ids) == set()
    assert _seen(conn, "r1", "researcher", None, ids) == set(ids)
    # the move model opened at v1, the direction model at v2 on another security's slice only
    _deploy(conn, "regular_60m_move", m["model_version_id"], "selected_v1", None, m["published_at"])
    dep_d = _deploy(
        conn, "regular_60m", d["model_version_id"], "selected_v2", ["sec_amd|open|no_news"], d["published_at"]
    )
    assert _seen(conn, "v1", "viewer", "selected_v1", ids) == {m["prediction_id"]}
    assert _seen(conn, "v2", "viewer", "selected_v2", ids) == {
        m["prediction_id"]
    }  # NVDA's slice did not pass
    assert _seen(conn, "v0", "viewer", None, ids) == set()  # no level: evidence and explanations only
    with as_user(conn, "v1", "viewer", "selected_v1"):  # evidence, explanation, scenarios stay readable
        assert conn.execute("select count(*) n from security_state_snapshots where snapshot_id = %s",
                            (d["snapshot_id"],)).fetchone()["n"] == 1  # fmt: skip
        assert conn.execute("select count(*) n from prediction_runs where snapshot_id = %s",
                            (d["snapshot_id"],)).fetchone()["n"] == 2  # fmt: skip
        assert conn.execute("select count(*) n from prediction_settlements s join predictions p using (prediction_id) "
                            "where p.prediction_id = %s", (d["prediction_id"],)).fetchone()["n"] == 0  # fmt: skip
    # a reviewer opens NVDA's slice once an assessment passed it (SYNTHETIC assessment row)
    conn.execute(
        """insert into audience_assessments (assessment_id, model_version_id, target_id, config_version, eligible_audience,
               passing_slices, slice_results, failed_conditions, metrics, as_of)
           values (%s, %s, 'regular_60m', 'audience-0.1', 'selected_v2', %s, '[]', '{}', '{}', now())""",
        (new_id("aas"), d["model_version_id"], Jsonb(["sec_amd|open|no_news", d["audience_slice"]])),
    )
    with pytest.raises(psycopg.errors.Error, match="slice_not_passed"):
        deploy.set_audience(conn, dep_d, "selected_v2", "u_rev", "open more", ["sec_mu|late|news"])
    dep2 = deploy.set_audience(
        conn, dep_d, "selected_v2", "u_rev", "NVDA open passed", ["sec_amd|open|no_news", d["audience_slice"]]
    )
    _backdate(conn, dep2, d["published_at"], 60)
    assert _seen(conn, "v2", "viewer", "selected_v2", ids) == set(ids)
    assert _seen(conn, "v1", "viewer", "selected_v1", ids) == {m["prediction_id"]}  # v1 never sees direction
    old = conn.execute("select state from model_deployments where deployment_id = %s", (dep_d,)).fetchone()
    assert old["state"] == "superseded"
    log = conn.execute("select * from audit_log where object_id = %s", (dep2,)).fetchone()
    assert log["action"] == "deployment_audience_changed" and log["actor"] == "u_rev"
    # narrowing never needs an assessment; closing everything goes back to internal
    dep3 = deploy.set_audience(conn, dep2, "internal", "u_rev", "close")
    _backdate(conn, dep3, d["published_at"], 30)
    assert _seen(conn, "v2", "viewer", "selected_v2", ids) == {m["prediction_id"]}
    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        deploy.set_audience(conn, dep3, "selected_v2", "u_res", "x", [d["audience_slice"]], role="researcher")


def test_ac31_rollups_only_for_open_unsliced_targets(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = _published(conn, provider, tmp_path)
    for target in TARGETS:  # SYNTHETIC rollup rows (replay forecasts are on-demand, never in the rollups)
        conn.execute(
            """insert into forecast_accuracy_rollups (security_id, target_id, group_key, "window", n_published, n_settled,
                   n_abstained, n_unsettleable, computed_at) values (%s, %s::target_id, 'all', 'rolling_20d', 40, 40, 0, 0, %s)""",
            (NVDA, target, SLOT),
        )
    q = "select distinct target_id::text t from forecast_accuracy_rollups"
    with as_user(conn, "v1", "viewer", "selected_v1"):
        assert {r["t"] for r in conn.execute(q).fetchall()} == set()
    _deploy(conn, "regular_60m_move", p["regular_60m_move"]["model_version_id"], "selected_v1", None, SLOT)
    _deploy(
        conn,
        "regular_60m",
        p["regular_60m"]["model_version_id"],
        "selected_v2",
        [p["regular_60m"]["audience_slice"]],
        SLOT,
    )
    with as_user(conn, "v1", "viewer", "selected_v3"):
        assert {r["t"] for r in conn.execute(q).fetchall()} == {
            "regular_60m_move"
        }  # direction rollups mix slices
    with as_user(conn, "r1", "researcher"):
        assert {r["t"] for r in conn.execute(q).fetchall()} == {"regular_60m", "regular_60m_move"}


def test_approval_levels_need_a_passing_assessment(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = _published(conn, provider, tmp_path)
    mid, mv = p["regular_60m"]["model_version_id"], p["regular_60m_move"]["model_version_id"]

    def check(model: str, target: str, audience: str, slices: list[str] | None) -> None:
        conn.execute(
            "select _audience_check(%s, %s, %s, %s)",
            (model, target, audience, Jsonb(slices) if slices else None),
        )

    check(mid, "regular_60m", "internal", None)  # internal never needs one
    with pytest.raises(psycopg.errors.Error, match="audience_below_target_level"):
        check(mid, "regular_60m", "selected_v1", None)
    with pytest.raises(psycopg.errors.Error, match="audience_not_assessed"):
        check(mid, "regular_60m", "selected_v2", ["x"])
    # the real assessment of this model: too little holdout and no settled live forecasts -> internal only
    after = datetime(
        2027, 6, 1, tzinfo=UTC
    )  # after the synthetic dataset's holdout (earlier: LookaheadError)
    a = assess(conn, mid, after)
    assert a.eligible_audience == "internal" and "live_sessions_lt_20" in a.failed_conditions
    assert a.passing_slices == []
    with pytest.raises(psycopg.errors.Error, match="audience_not_passed"):
        check(mid, "regular_60m", "selected_v2", ["sec_nvda|open|no_news"])
    am = assess(conn, mv, after)
    assert am.eligible_audience == "internal" and "live_p80_coverage_outside_band" in am.failed_conditions
    row = conn.execute(
        "select * from audience_assessments where assessment_id = %s", (am.assessment_id,)
    ).fetchone()
    assert row["config_version"] == "audience-0.1" and row["metrics"]["band"] == [0.77, 0.83]
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update audience_assessments set eligible_audience = 'selected_v1' where assessment_id = %s",
                     (am.assessment_id,))  # fmt: skip


def test_assessment_refuses_rows_after_as_of(conn, provider, tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = _published(conn, provider, tmp_path)
    mid = p["regular_60m"]["model_version_id"]
    ds = conn.execute("select dataset_version_id from training_runs t join model_versions m using (training_run_id) "
                      "where m.model_version_id = %s", (mid,)).fetchone()["dataset_version_id"]  # fmt: skip
    from sr.train.train import load_dataset

    frame = load_dataset(conn, ds)[1]
    last = pd.to_datetime(frame.loc[frame["split"] == "holdout", "sample_ts"], utc=True).max()
    with pytest.raises(LookaheadError):
        assess(conn, mid, last.to_pydatetime() - timedelta(days=1), ds, frame=frame)


# ---------------------------------------------------------------- invitation-only accounts
def test_invitations_grants_and_revocation(conn) -> None:  # type: ignore[no-untyped-def]
    def call(actor: str, role: str, sql: str, args: tuple) -> object:  # type: ignore[type-arg]
        return deploy._call(conn, actor, role, sql, args)

    with pytest.raises(psycopg.errors.Error, match="not allowed"):
        call(
            "u_res",
            "researcher",
            "select access_invite(%s, %s, %s)",
            ("a@example.test", "viewer", "selected_v1"),
        )
    with pytest.raises(psycopg.errors.Error, match="check constraint"):  # a viewer needs a level
        call("u_admin", "admin", "select access_invite(%s, %s, %s)", ("a@example.test", "viewer", "internal"))
    inv = call("u_admin", "admin", "select access_invite(%s, %s, %s, %s)",
               (" A@Example.test ", "viewer", "selected_v1", "SYNTHETIC invite"))  # fmt: skip
    with pytest.raises(psycopg.errors.Error, match="already exists"):
        call(
            "u_admin",
            "admin",
            "select access_invite(%s, %s, %s)",
            ("a@example.test", "viewer", "selected_v2"),
        )
    with as_user(conn, "u_admin", "admin"):
        assert conn.execute("select email from access_invitations").fetchone()["email"] == "a@example.test"
    with as_user(conn, "v9", "viewer", "selected_v1"):
        assert conn.execute("select count(*) n from access_invitations").fetchone()["n"] == 0  # admin only
    # the web server accepts it with the service role (no grant to signed-in users)
    with as_user(conn, "u_new", "viewer"), pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select * from access_accept(%s, 'u_new', 'a@example.test')", (inv,))
    with pytest.raises(psycopg.errors.Error, match="another address"):
        conn.execute("select * from access_accept(%s, 'u_new', 'b@example.test')", (inv,))
    g = conn.execute("select * from access_accept(%s, 'u_new', 'a@example.test')", (inv,)).fetchone()
    assert (g["app_role"], g["audience"]) == ("viewer", "selected_v1")
    with pytest.raises(psycopg.errors.Error, match="not open"):
        conn.execute("select * from access_accept(%s, 'u_new', 'a@example.test')", (inv,))
    with as_user(conn, "u_new", "viewer"):  # the grant decides the level (no audience claim in the JWT)
        assert conn.execute("select app_role() r, app_audience() a").fetchone() == {
            "r": "viewer",
            "a": "selected_v1",
        }
        assert conn.execute("select count(*) n from access_grants").fetchone()["n"] == 1  # own rows only
    call(
        "u_admin",
        "admin",
        "select access_change(%s, %s, %s, %s)",
        ("u_new", "viewer", "selected_v2", "passed v2"),
    )
    with as_user(conn, "u_new", "viewer", "selected_v1"):
        assert conn.execute("select app_audience() a").fetchone()["a"] == "selected_v2"
    with pytest.raises(psycopg.errors.Error, match="own access"):
        call("u_admin", "admin", "select access_revoke(%s, %s)", ("u_admin", "x"))
    call("u_admin", "admin", "select access_revoke(%s, %s)", ("u_new", "left the team"))
    with as_user(conn, "u_new", "researcher"):  # a revoke wins over the JWT at once
        assert conn.execute("select app_role() r, app_audience() a").fetchone() == {"r": "none", "a": "none"}
        assert conn.execute("select count(*) n from securities").fetchone()["n"] == 0
    acts = [
        r["action"] for r in conn.execute("select action from audit_log order by at, audit_id").fetchall()
    ]
    assert sorted(acts) == sorted(["access_invited", "access_accepted", "access_changed", "access_revoked"])
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update access_grants set audience = 'selected_v3'")
    with pytest.raises(psycopg.errors.Error, match="IMMUTABLE"):
        conn.execute("update access_invitations set email = 'c@example.test'")
    # an expired invitation cannot be accepted
    inv2 = call(
        "u_admin",
        "admin",
        "select access_invite(%s, %s, %s, %s, %s)",
        ("c@example.test", "researcher", "internal", None, 1),
    )
    conn.execute("alter table access_invitations disable trigger access_invitations_guard")
    conn.execute(
        "update access_invitations set expires_at = now() - interval '1 day' where invitation_id = %s",
        (inv2,),
    )
    conn.execute("alter table access_invitations enable trigger access_invitations_guard")
    with pytest.raises(psycopg.errors.Error, match="expired"):
        conn.execute("select * from access_accept(%s, 'u_c', 'c@example.test')", (inv2,))
    call("u_admin", "admin", "select access_invitation_revoke(%s, %s)", (inv2, "sent by mistake"))
    with as_user(conn, "u_admin", "admin"):
        r = conn.execute(
            "select revoked_by, revoke_reason from access_invitations where invitation_id = %s", (inv2,)
        ).fetchone()
    assert r == {"revoked_by": "u_admin", "revoke_reason": "sent by mistake"}
