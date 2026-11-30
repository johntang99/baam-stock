"""Evaluations of a candidate against a comparator (DP 3.04-3.06; DC model_evaluations; OQ-72).

Rows come from two places:
  holdout  the holdout split of a dataset version, scored offline by both models (same rows, same inputs);
  shadow   live shadow forecasts paired with the live forecast made at the same point (sr.forecast.shadow), only
           once settled and only up to `as_of` — a forecast whose window has not ended never reaches a score (AC-20).
The result (paired metrics + gate) is written as one immutable model_evaluations row.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from sr.calendar.calendar import ET
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.compare import Comparison, compare_direction, compare_move
from sr.eval.gate import GateOutcome, apply_gate
from sr.eval.metrics import CLASSES
from sr.ids import new_id
from sr.timeguard import ensure_utc


@dataclass(frozen=True)
class Direction:
    model_version_id: str
    family: str
    param_layers: str
    model: Any  # MarketLogit | GbdtDirection | None (class_frequency)
    class_frequency: dict[str, float]

    def proba(self, frame: pd.DataFrame, event_times: pd.DataFrame | None) -> np.ndarray:
        if self.model is None:
            return np.tile([self.class_frequency[c] for c in CLASSES], (len(frame), 1))
        from sr.train.candidates import augment
        from sr.train.train import design

        x = augment(frame, self.model.features, event_times)
        X = design(x, self.model.features)
        if hasattr(self.model, "proba_slot") and "sample_ts" in frame:  # recalibrated: per slot (DP 3.12)
            slots = [_slot(t) for t in pd.to_datetime(frame["sample_ts"], utc=True)]
            out = np.empty((len(frame), len(CLASSES)))
            for s in set(slots):
                m = np.asarray([x == s for x in slots])
                out[m] = self.model.proba_slot(X[m], s)
            return out
        return np.asarray(self.model.proba(X))


def model_row(conn: Conn, model_version_id: str) -> dict[str, Any]:
    r = conn.execute(
        "select * from model_versions where model_version_id = %s", (model_version_id,)
    ).fetchone()
    if r is None:
        raise KeyError(model_version_id)
    return dict(r)


def load_direction(conn: Conn, model_version_id: str) -> Direction:

    r = model_row(conn, model_version_id)
    if r["model_family"] == "class_frequency":
        return Direction(
            model_version_id,
            "class_frequency",
            r["param_layers"],
            None,
            dict(r["hyperparams"]["class_frequency"]),
        )
    from sr.forecast.run import direction_from_row

    model, refs = direction_from_row(conn, r)
    return Direction(model_version_id, r["model_family"], r["param_layers"], model, refs["class_frequency"])


def _slot(ts: pd.Timestamp) -> str | None:
    hhmm = ts.tz_convert(ET).strftime("%H:%M")
    for s in load("forecast_schedule")["slots"]:
        if s["time_et"] == hhmm and "regular_60m" in s["target_ids"]:
            return str(s["slot_id"])
    return None


def holdout_rows(
    conn: Conn,
    candidate: str,
    comparator: str,
    dataset_version_id: str,
    event_times: pd.DataFrame | None = None,
    frame: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Both models on the dataset's holdout rows (regular_60m). `frame` overrides the stored rows (tests)."""
    from sr.features.event_feats import event_times as db_event_times
    from sr.train.models.market_event import with_events
    from sr.train.train import add_derived, load_dataset

    f = frame if frame is not None else load_dataset(conn, dataset_version_id)[1]
    k = add_derived(f[f["exclusion"].isna() & (f["split"] == "holdout")]).reset_index(drop=True)
    if event_times is None and len(k):
        last = pd.to_datetime(k["sample_ts"], utc=True).max().to_pydatetime()
        event_times = db_event_times(conn, sorted(k["security_id"].unique()), last)
    k = with_events(k, event_times)
    a, b = load_direction(conn, candidate), load_direction(conn, comparator)
    pa, pb = a.proba(k, event_times), b.proba(k, event_times)
    return pd.DataFrame(
        {
            "key": [
                f"{s}|{t.isoformat()}"
                for s, t in zip(k["security_id"], pd.to_datetime(k["sample_ts"], utc=True), strict=True)
            ],
            "security_id": k["security_id"],
            "session_date": k["session_date"].astype(str),
            "subset": "holdout",
            "label": k["label"],
            "cand_p": list(pa),
            "comp_p": list(pb),
            "slot": [_slot(t) for t in pd.to_datetime(k["sample_ts"], utc=True)],
            "event_cluster": k["event_cluster"] if "event_cluster" in k else None,
            "has_event": (k["f_event_active"] > 0).astype(str).str.lower() if "f_event_active" in k else None,
        }
    )


def shadow_rows(
    conn: Conn, candidate: str, target_id: str, as_of: datetime, comparator_shadow: str | None = None
) -> pd.DataFrame:
    """Shadow forecasts of `candidate` with their live pair, settled by as_of (window ended). The outcome comes
    from whichever of the two was settled; a model that abstained there has None (coverage).
    `comparator_shadow`: pair with that model's shadow forecast of the same live forecast instead (two models both
    in shadow, e.g. the company layer against the sector model, D-36)."""
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    pair = (
        "join predictions lp on lp.prediction_id = p.shadow_of_prediction_id"
        if comparator_shadow is None
        else """join predictions lp on lp.shadow_of_prediction_id = p.shadow_of_prediction_id
             join prediction_runs lr on lr.run_id = lp.run_id and lr.model_version_id = %(comp)s"""
    )
    rows = conn.execute(
        f"""select p.prediction_id, p.security_id, p.schedule_slot_id, sn.session_date, p.probabilities as cp,
                  p.move_quantiles as cq, p.status as cs, lp.probabilities as kp, lp.move_quantiles as kq,
                  lp.status as ks, coalesce(s.outcome_class, ls.outcome_class) as label,
                  abs(coalesce(s.relative_return_pp, ls.relative_return_pp)) as label_value, p.target_end_at,
                  lp.published_at
             from predictions p
             join prediction_runs r on r.run_id = p.run_id
             {pair}
             join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
             join prediction_targets tg on tg.target_row_id = p.target_row_id and tg.target_id = %(target)s::target_id
             left join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                  and s.settled_at <= %(t)s and s.invalid_reason is null
             left join prediction_settlements ls on ls.prediction_id = lp.prediction_id and ls.is_reporting_version
                  and ls.settled_at <= %(t)s and ls.invalid_reason is null
            where r.model_version_id = %(cand)s and p.shadow_of_prediction_id is not null
              and coalesce(p.target_end_at, lp.target_end_at) <= %(t)s
              and coalesce(s.prediction_id, ls.prediction_id) is not null
            order by lp.published_at""",
        {"target": target_id, "t": t, "cand": candidate, "comp": comparator_shadow},
    ).fetchall()
    out = []
    for r in rows:
        d = {
            "key": r["prediction_id"],
            "security_id": r["security_id"],
            "session_date": str(r["session_date"]),
            "subset": "shadow",
            "slot": r["schedule_slot_id"],
            "event_cluster": None,
            "has_event": None,
        }
        if target_id == "regular_60m":
            d |= {
                "label": r["label"],
                "cand_p": [float(r["cp"][c]) for c in CLASSES] if r["cp"] else None,
                "comp_p": [float(r["kp"][c]) for c in CLASSES] if r["kp"] else None,
            }
        else:
            d |= {"label_value": float(r["label_value"]), "cand_q": r["cq"], "comp_q": r["kq"]}
        if target_id == "regular_60m" and d["label"] is None:
            continue
        out.append(d)
    return pd.DataFrame(out)


@dataclass(frozen=True)
class EvaluationResult:
    evaluation_id: str
    comparison: Comparison
    gate: GateOutcome


def write_evaluation(
    conn: Conn,
    candidate: str,
    comparator: str,
    comp: Comparison,
    gate: GateOutcome,
    now: datetime | None = None,
) -> str:
    eid = new_id("eval")
    conn.execute(
        """insert into model_evaluations (evaluation_id, candidate_model_version_id, comparator_model_version_id,
               target_id, eval_subset, common_coverage, metrics, n_independent_days, n_event_clusters,
               gate_config_version, gate_result, failed_conditions, created_at)
           values (%s, %s, %s, %s::target_id, %s, %s, %s, %s, %s, %s, %s::gate_result, %s, coalesce(%s, now()))""",
        (
            eid,
            candidate,
            comparator,
            comp.target_id,
            comp.eval_subset,
            jsonb(comp.common_coverage),
            jsonb(comp.metrics | {"gate": gate.meta}),
            comp.n_independent_days,
            comp.n_event_clusters,
            gate.meta["version"],
            gate.result,
            gate.failed_conditions,
            now,
        ),
    )
    return eid


def evaluate_candidate(
    conn: Conn,
    candidate: str,
    comparator: str,
    dataset_version_id: str | None,
    as_of: datetime,
    include_shadow: bool = True,
    seed: int = 20261129,
    event_times: pd.DataFrame | None = None,
    frame: pd.DataFrame | None = None,
    cluster_first_known: dict[str, Any] | None = None,
    version: str = "gate-0.1",
    comparator_in_shadow: bool = False,
) -> EvaluationResult:
    """Holdout (when a dataset is given) + shadow (settled by as_of) -> comparison, gate, one evaluation row.
    `comparator_in_shadow`: the comparator is itself a shadow model, paired on the same live forecasts."""
    cm = model_row(conn, candidate)
    target = str(cm["target_id"])
    parts = []
    if dataset_version_id is not None and target == "regular_60m":
        parts.append(holdout_rows(conn, candidate, comparator, dataset_version_id, event_times, frame))
    if include_shadow:
        parts.append(
            shadow_rows(conn, candidate, target, as_of, comparator if comparator_in_shadow else None)
        )
    parts = [p for p in parts if len(p)]
    if not parts:
        raise ValueError("nothing to evaluate: no holdout rows and no settled shadow forecasts")
    rows = pd.concat(parts, ignore_index=True)
    if target == "regular_60m":
        freq = load_direction(conn, comparator).class_frequency
        comp = compare_direction(rows, seed, freq, cluster_first_known, target)
    else:
        comp = compare_move(rows, seed, cluster_first_known, target)
    gate = apply_gate(comp, str(cm["param_layers"]), version)
    return EvaluationResult(write_evaluation(conn, candidate, comparator, comp, gate, as_of), comp, gate)
