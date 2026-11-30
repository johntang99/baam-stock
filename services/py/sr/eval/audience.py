"""Visibility-level assessment of a model (D-33, MP §12; DP 3.10; config/gates/audience-0.1.yaml; AC-31; OQ-74).

`assess()` decides which level of the internal daily-use pages a model may be opened to, and writes one immutable
audience_assessments row:
- regular_60m_move (v1): the nominal 80 % interval's measured coverage lies in the band on the holdout (the move
  training run's own holdout metrics) AND on the model's settled live / shadow forecasts; holdout pinball loss beats
  har_vol (paired, CI upper < 0); enough holdout and live sessions.
- regular_60m (v2): per slice (security x time of day x news, sr.eval.slices), BSS against class_frequency > 0 with
  the session-block bootstrap CI lower bound > 0, separately on the holdout AND on live / shadow, each with at least
  `slice_min_rows` rows; slices with fewer rows are listed with counts only and never pass.
Passing changes nothing by itself: a reviewer opens the level (model_approve / deployment_set_audience), and the
database refuses a level or slice the latest assessment did not pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from sr.db import Conn, jsonb
from sr.eval import slices as sl
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.ids import new_id
from sr.timeguard import assert_not_after, ensure_utc


@dataclass(frozen=True)
class Assessment:
    assessment_id: str
    model_version_id: str
    target_id: str
    eligible_audience: str
    passing_slices: list[str]
    slice_results: list[dict[str, Any]]
    failed_conditions: list[str]
    metrics: dict[str, Any]


def cfg() -> dict[str, Any]:
    return sl.cfg()


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


# ---------------------------------------------------------------- rows
def live_direction_rows(conn: Conn, model_version_id: str, as_of: datetime) -> pd.DataFrame:
    """The model's own settled primary or shadow forecasts whose window ended by as_of (on-demand / supplement
    forecasts are never scored, D-23)."""
    from sr.features.event_feats import event_times

    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = conn.execute(
        """select p.prediction_id, p.security_id, p.published_at, p.audience_slice, p.probabilities,
                  s.outcome_class, s.settled_at, sn.session_date
             from predictions p join prediction_runs r using (run_id)
             join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
             join prediction_targets tg on tg.target_row_id = p.target_row_id and tg.target_id = 'regular_60m'
             join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                  and s.settled_at <= %(t)s and s.invalid_reason is null and s.outcome_class is not null
            where r.model_version_id = %(m)s and p.probabilities is not null and p.target_end_at <= %(t)s
              and (p.is_primary or p.shadow_of_prediction_id is not null)
            order by p.published_at""",
        {"m": model_version_id, "t": t},
    ).fetchall()
    f = pd.DataFrame([dict(r) for r in rows])
    if f.empty:
        return pd.DataFrame(columns=["key", "security_id", "session_date", "slice", "label", "p"])
    assert_not_after(pd.to_datetime(f["settled_at"], utc=True), as_of, "settlements")
    missing = f["audience_slice"].isna()
    if missing.any():  # forecasts written before contract-0.7.9 have no stored key: same rule, point in time
        ev = event_times(conn, sorted(f["security_id"].unique()), t)
        f.loc[missing, "audience_slice"] = [
            sl.slice_for(s, pd.Timestamp(at), ev)
            for s, at in zip(f.loc[missing, "security_id"], f.loc[missing, "published_at"], strict=True)
        ]
    return pd.DataFrame(
        {
            "key": f["prediction_id"],
            "security_id": f["security_id"],
            "session_date": f["session_date"].astype(str),
            "slice": f["audience_slice"],
            "label": f["outcome_class"],
            "p": [[float(d[c]) for c in CLASSES] for d in f["probabilities"]],
        }
    )


def holdout_direction_rows(
    conn: Conn,
    model_version_id: str,
    baseline_id: str,
    dataset_version_id: str,
    as_of: datetime,
    event_times: pd.DataFrame | None = None,
    frame: pd.DataFrame | None = None,
) -> pd.DataFrame:
    from sr.eval.evaluation import holdout_rows

    h = holdout_rows(conn, model_version_id, baseline_id, dataset_version_id, event_times, frame)
    if h.empty:
        return pd.DataFrame(columns=["key", "security_id", "session_date", "slice", "label", "p"])
    ts = pd.to_datetime([k.split("|", 1)[1] for k in h["key"]], utc=True)
    assert_not_after(ts, as_of, "holdout rows")
    news = (
        h["has_event"].astype(str).eq("true")
        if "has_event" in h and h["has_event"].notna().all()
        else pd.Series(False, index=h.index)
    )
    return pd.DataFrame(
        {
            "key": h["key"],
            "security_id": h["security_id"],
            "session_date": h["session_date"].astype(str),
            "slice": [
                sl.slice_key(s, t, bool(n)) for s, t, n in zip(h["security_id"], ts, news, strict=True)
            ],
            "label": h["label"],
            "p": h["cand_p"],
        }
    )


# ---------------------------------------------------------------- statistics
def bss_with_ci(rows: pd.DataFrame, class_frequency: dict[str, float], seed: int) -> dict[str, Any]:
    """BSS vs class_frequency on these rows with a session-block bootstrap CI."""
    b = cfg()["bootstrap"]
    n = len(rows)
    out: dict[str, Any] = {"n": n, "n_sessions": int(rows["session_date"].nunique()) if n else 0}
    if n == 0:
        return out | {"bss": None, "ci95": [None, None]}
    y = rows["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)
    oh = np.eye(3)[y]
    p = np.asarray(rows["p"].tolist(), dtype=float).reshape(-1, 3)
    ref = np.asarray([class_frequency[c] for c in CLASSES])
    bm, br = ((p - oh) ** 2).sum(axis=1), ((ref - oh) ** 2).sum(axis=1)

    def bss(ix: np.ndarray) -> float:
        s = br[ix].sum()
        return float(1 - bm[ix].sum() / s) if s > 0 else float("nan")

    est, lo, hi = index_bootstrap(
        n, list(rows["session_date"]), bss, seed, int(b["n_resamples"]), float(b["ci"])
    )
    return out | {"bss": _r(est), "ci95": [_r(lo), _r(hi)]}


def _baseline(conn: Conn, model: dict[str, Any]) -> tuple[str, dict[str, float]]:
    r = conn.execute(
        "select model_version_id, hyperparams from model_versions where training_run_id = %s and model_family = 'class_frequency'",
        (model["training_run_id"],),
    ).fetchone()
    if r is None:
        raise KeyError(f"{model['model_version_id']}: its training run has no class_frequency baseline")
    return str(r["model_version_id"]), {c: float(r["hyperparams"]["class_frequency"][c]) for c in CLASSES}


def judge_direction(
    hold: pd.DataFrame, live: pd.DataFrame, freq: dict[str, float], seed: int
) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """Pure v2 rule on (holdout, live) rows with a `slice` column: (passing slices, per-slice results, failed)."""
    c = cfg()["v2"]
    failed: list[str] = []
    hs, ls = int(hold["session_date"].nunique()), int(live["session_date"].nunique())
    if hs < int(c["holdout_sessions_min"]):
        failed.append(f"holdout_sessions_lt_{c['holdout_sessions_min']}")
    if ls < int(c["live_sessions_min"]):
        failed.append(f"live_sessions_lt_{c['live_sessions_min']}")
    keys = sorted(set(hold["slice"]) | set(live["slice"]))
    results, passing = [], []
    for i, k in enumerate(keys):
        h = bss_with_ci(hold[hold["slice"] == k], freq, seed + 2 * i)
        lv = bss_with_ci(live[live["slice"] == k], freq, seed + 2 * i + 1)
        why = []
        for name, part in (("holdout", h), ("live", lv)):
            if part["n"] < int(c["slice_min_rows"]):
                why.append(f"{name}_rows_lt_{c['slice_min_rows']}")
            elif part["ci95"][0] is None or part["ci95"][0] <= float(c["bss_ci_lower_gt"]):
                why.append(f"{name}_bss_ci_lower_not_above_{c['bss_ci_lower_gt']}")
        ok = not why and not failed
        results.append(
            sl.parse(k) | {"slice": k, "holdout": h, "live": lv, "passed": ok, "failed_conditions": why}
        )
        if ok:
            passing.append(k)
    if not passing and not failed:
        failed.append("no_slice_passed")
    return passing, results, failed


def assess_direction(
    conn: Conn,
    model: dict[str, Any],
    as_of: datetime,
    dataset_version_id: str | None,
    event_times: pd.DataFrame | None = None,
    frame: pd.DataFrame | None = None,
    seed: int = 20261130,
) -> tuple[str, list[str], list[dict[str, Any]], list[str], dict[str, Any]]:
    base_id, freq = _baseline(conn, model)
    ds = (
        dataset_version_id
        or (
            conn.execute(
                "select dataset_version_id from training_runs where training_run_id = %s",
                (model["training_run_id"],),
            ).fetchone()
            or {}
        )["dataset_version_id"]
    )
    hold = holdout_direction_rows(conn, model["model_version_id"], base_id, ds, as_of, event_times, frame)
    live = live_direction_rows(conn, model["model_version_id"], as_of)
    passing, results, failed = judge_direction(hold, live, freq, seed)
    keys = [r["slice"] for r in results]
    eligible = "selected_v2" if passing else "internal"
    metrics = {
        "reference": "class_frequency",
        "baseline_model_version_id": base_id,
        "dataset_version_id": ds,
        "holdout": bss_with_ci(hold, freq, seed - 1),
        "live": bss_with_ci(live, freq, seed - 2),
        "n_slices": len(keys),
        "n_passing": len(passing),
    }
    return eligible, passing, results, failed, metrics


def assess_move(
    conn: Conn, model: dict[str, Any], as_of: datetime
) -> tuple[str, list[str], list[dict[str, Any]], list[str], dict[str, Any]]:
    c = cfg()["v1"]
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    m = {
        (r["group_key"], r["metric"], r["reference_model"]): dict(r)
        for r in conn.execute(
            """select group_key, metric, reference_model::text as reference_model, value, ci95_high, denominator
                 from training_run_metrics where training_run_id = %s and subset = 'holdout'""",
            (model["training_run_id"],),
        ).fetchall()
    }
    cov = m.get(("all|p80", "interval_coverage", None))
    pin = m.get(("all", "pinball_loss", "har_vol"))
    days = m.get(("all", "n_effective", None))
    rows = conn.execute(
        """select p.move_quantiles, s.abs_relative_move_pp, s.settled_at, sn.session_date
             from predictions p join prediction_runs r using (run_id)
             join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
             join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                  and s.settled_at <= %(t)s and s.invalid_reason is null and s.abs_relative_move_pp is not null
            where r.model_version_id = %(m)s and p.move_quantiles is not null and p.target_end_at <= %(t)s
              and (p.is_primary or p.shadow_of_prediction_id is not null)""",
        {"m": model["model_version_id"], "t": t},
    ).fetchall()
    assert_not_after([r["settled_at"] for r in rows], as_of, "settlements")
    inside = [float(r["abs_relative_move_pp"]) <= float(r["move_quantiles"]["p80"]) for r in rows]
    live_cov = float(np.mean(inside)) if inside else None
    live_days = len({r["session_date"] for r in rows})
    lo, hi = (float(x) for x in c["p80_coverage_band"])
    failed: list[str] = []
    if days is None or float(days["value"]) < int(c["holdout_sessions_min"]):
        failed.append(f"holdout_sessions_lt_{c['holdout_sessions_min']}")
    if cov is None or not lo <= float(cov["value"]) <= hi:
        failed.append("holdout_p80_coverage_outside_band")
    if pin is None or pin["ci95_high"] is None or float(pin["ci95_high"]) >= float(c["pinball_ci_upper_lt"]):
        failed.append(f"holdout_pinball_vs_{c['pinball_vs']}_ci_upper_not_below_0")
    if live_days < int(c["live_sessions_min"]):
        failed.append(f"live_sessions_lt_{c['live_sessions_min']}")
    if len(rows) < int(c["min_rows"]) or live_cov is None or not lo <= live_cov <= hi:
        failed.append("live_p80_coverage_outside_band")
    metrics = {
        "holdout": {
            "coverage_p80": _r(float(cov["value"])) if cov else None,
            "pinball_diff_vs_har": _r(float(pin["value"])) if pin else None,
            "pinball_diff_ci95_upper": _r(float(pin["ci95_high"]))
            if pin and pin["ci95_high"] is not None
            else None,
            "n_sessions": int(float(days["value"])) if days else 0,
        },
        "live": {"coverage_p80": _r(live_cov), "n": len(rows), "n_sessions": live_days},
        "band": [lo, hi],
    }
    return ("internal" if failed else "selected_v1"), [], [], failed, metrics


def assess(
    conn: Conn,
    model_version_id: str,
    as_of: datetime,
    dataset_version_id: str | None = None,
    event_times: pd.DataFrame | None = None,
    frame: pd.DataFrame | None = None,
) -> Assessment:
    model = conn.execute(
        "select * from model_versions where model_version_id = %s", (model_version_id,)
    ).fetchone()
    if model is None:
        raise KeyError(model_version_id)
    model = dict(model)
    target = str(model["target_id"])
    if target == "regular_60m":
        res = assess_direction(conn, model, as_of, dataset_version_id, event_times, frame)
    elif target == "regular_60m_move":
        res = assess_move(conn, model, as_of)
    else:
        raise ValueError(f"{target}: no visibility rule for this target yet (v3 targets have no model)")
    eligible, passing, results, failed, metrics = res
    aid = new_id("aas")
    conn.execute(
        """insert into audience_assessments (assessment_id, model_version_id, target_id, config_version,
               eligible_audience, passing_slices, slice_results, failed_conditions, metrics, as_of)
           values (%s, %s, %s::target_id, %s, %s::audience, %s, %s, %s, %s, %s)""",
        (aid, model_version_id, target, cfg()["audience_config_version"], eligible, jsonb(passing),
         jsonb(results), failed, jsonb(metrics), ensure_utc(as_of, "as_of").to_pydatetime()),
    )  # fmt: skip
    return Assessment(aid, model_version_id, target, eligible, passing, results, failed, metrics)
