"""Rolling recalibration (MP §7.1 ③; DP 3.12; config/eval_fva.yaml recalibration; AC-55; OQ-74).

From the live direction model's own settled primary forecasts of the last `window_sessions` sessions (published
probabilities -> outcome), a post-calibrator is fitted per schedule slot with enough rows and a pooled one for the
rest. The result is a NEW model version (new `calibration_version`, same coefficients: the artifact points at the
base model and adds the post-calibrators) registered with its own training run (trigger `drift` or `manual`) and put
in shadow. It never replaces the live model: it is evaluated in shadow like any candidate (≥ 20 sessions, D-21) and
a reviewer approves it or not. Published forecasts and settlements are only read.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from sr.calendar import get_calendar
from sr.config import load, repo_root
from sr.db import Conn, jsonb
from sr.eval.metrics import CLASSES
from sr.ids import new_id
from sr.timeguard import assert_not_after, ensure_utc
from sr.train.calibrate import Calibrator

POOLED = "*"


@dataclass
class Recalibrated:
    """A direction model followed by a post-calibrator per slot (POOLED for every other slot)."""

    base: Any
    post: dict[str, Calibrator]
    base_model_version_id: str

    @property
    def features(self) -> list[str]:
        return list(self.base.features)

    @property
    def classes(self) -> list[str]:
        return list(self.base.classes)

    @property
    def family(self) -> str:
        return str(self.base.family)

    def proba_slot(self, X: np.ndarray, slot_id: str | None) -> np.ndarray:
        cal = self.post.get(slot_id or "", self.post[POOLED])
        return cal.transform(np.asarray(self.base.proba(X)))

    def proba(self, X: np.ndarray) -> np.ndarray:
        return self.proba_slot(X, None)


@dataclass(frozen=True)
class RecalResult:
    status: str  # created | insufficient
    model_version_id: str | None
    training_run_id: str | None
    calibration_version: str | None
    n_rows: int
    groups: dict[str, int]


def cfg() -> dict[str, Any]:
    return dict(load("eval_fva")["recalibration"])


def settled_rows(
    conn: Conn, model_version_id: str, as_of: datetime, window_sessions: int
) -> list[dict[str, Any]]:
    """The model's settled PRIMARY live forecasts (no shadow, no on-demand) of the last N sessions up to as_of."""
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    cal = get_calendar()
    end = cal.session_for_instant(t)
    start = end.session_date
    for _ in range(window_sessions - 1):
        start = cal.previous_open_session(start).session_date
    rows = [
        dict(r)
        for r in conn.execute(
            """select p.prediction_id, p.probabilities, p.schedule_slot_id, s.outcome_class, s.settled_at, sn.session_date
                 from predictions p join prediction_runs r using (run_id)
                 join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
                 join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                      and s.settled_at <= %(t)s and s.invalid_reason is null and s.outcome_class is not null
                where r.model_version_id = %(m)s and p.is_primary and p.shadow_of_prediction_id is null
                  and p.probabilities is not null and sn.session_date between %(a)s and %(b)s
                order by p.published_at""",
            {"m": model_version_id, "t": t, "a": start, "b": end.session_date},
        ).fetchall()
    ]
    assert_not_after([r["settled_at"] for r in rows], as_of, "settlements")
    return rows


def fit_post(rows: list[dict[str, Any]], c: dict[str, Any]) -> tuple[dict[str, Calibrator], dict[str, int]]:
    p = np.asarray([[float(r["probabilities"][k]) for k in CLASSES] for r in rows], dtype=float)
    y = np.asarray([CLASSES.index(r["outcome_class"]) for r in rows], dtype=int)
    iso = int(c["isotonic_min_rows"])
    floor = float(c.get("prob_floor", 0.0))
    post = {POOLED: Calibrator.fit(p, y, iso, floor)}
    groups = {POOLED: len(rows)}
    key = str(c["group_by"])
    slots = np.asarray([r.get(key) or "" for r in rows])
    for s in sorted(set(slots) - {""}):
        m = slots == s
        if int(m.sum()) >= int(c["group_min_rows"]):
            post[str(s)] = Calibrator.fit(p[m], y[m], iso, floor)
            groups[str(s)] = int(m.sum())
    return post, groups


def recalibrate(
    conn: Conn,
    base_model_version_id: str,
    as_of: datetime,
    out_dir: Path | None = None,
    trigger: str = "drift",
    requested_by: str = "system:recalibration",
    note: str | None = None,
) -> RecalResult:
    c = cfg()
    base = conn.execute(
        "select * from model_versions where model_version_id = %s", (base_model_version_id,)
    ).fetchone()
    if base is None or base["target_id"] != "regular_60m" or base["model_family"] == "class_frequency":
        raise ValueError(f"{base_model_version_id}: not a regular_60m direction model")
    base = dict(base)
    rows = settled_rows(conn, base_model_version_id, as_of, int(c["window_sessions"]))
    if len(rows) < int(c["min_rows"]):
        return RecalResult("insufficient", None, None, None, len(rows), {})
    post, groups = fit_post(rows, c)
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    tr = conn.execute(
        "select * from training_runs where training_run_id = %s", (base["training_run_id"],)
    ).fetchone()
    base_art = json.loads(_base_meta(base))
    meta = {"version": c["version"], "window_sessions": int(c["window_sessions"]), "group_by": c["group_by"],
            "groups": groups, "as_of": t.isoformat(), "rows": [r["prediction_id"] for r in rows]}  # fmt: skip
    config_hash = hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()
    key = (
        "recal|"
        + hashlib.sha256(f"{base_model_version_id}|{config_hash}|{sorted(meta['rows'])}".encode()).hexdigest()
    )
    prior = conn.execute(
        "select training_run_id, artifact_paths from training_runs where idempotency_key = %s", (key,)
    ).fetchone()
    if prior is not None:  # same base, same rows, same rule: the same candidate
        ap = prior["artifact_paths"]
        return RecalResult("created", ap["model_version_id"], prior["training_run_id"], ap["calibration_version"],
                           len(rows), groups)  # fmt: skip
    run_id, mdl_id, freq_id = new_id("tr"), new_id("mdl"), new_id("mdl")
    method = post[POOLED].method
    cal_version = f"recal_{method}_{run_id}"
    d = (out_dir or repo_root() / load("train")["output_dir"]) / run_id
    d.mkdir(parents=True, exist_ok=True)
    art = {
        "kind": "recalibrated",
        "model_version_id": mdl_id,
        "base_model_version_id": base_model_version_id,
        "base_artifact_sha256": base["artifact_sha256"],
        "target_id": "regular_60m",
        "training_run_id": run_id,
        "calibration_version": cal_version,
        "post": {k: v.to_dict() for k, v in post.items()},
        "references": base_art["references"],
        "recalibration": {k: v for k, v in meta.items() if k != "rows"} | {"n_rows": len(rows)},
    }
    p = d / "recalibrated.json"
    p.write_text(json.dumps(art, indent=2, sort_keys=True) + "\n")
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    paths = {"recalibrated": str(p), "sha256": sha, "model_version_id": mdl_id,
             "baseline_model_version_id": freq_id, "calibration_version": cal_version}  # fmt: skip
    conn.execute(
        """insert into training_runs (training_run_id, dataset_version_id, trigger, parent_model_version_id, code_version,
               config_hash, random_seed, status, stage, started_at, finished_at, artifact_paths, idempotency_key)
           values (%s, %s, %s::training_trigger, %s, %s, %s, 0, 'completed', 'recalibration', %s, %s, %s, %s)""",
        (run_id, tr["dataset_version_id"] if tr else None, trigger, base_model_version_id, _code(), config_hash, t, t,
         jsonb(paths), key),
    )  # fmt: skip
    from sr.train.train import register_models

    hp = dict(base["hyperparams"] or {}) | {"recalibration": art["recalibration"] | {
        "base_model_version_id": base_model_version_id}}  # fmt: skip
    freq = conn.execute(
        "select hyperparams from model_versions where training_run_id = %s and model_family = 'class_frequency'",
        (base["training_run_id"],),
    ).fetchone()
    register_models(
        conn,
        run_id,
        "regular_60m",
        paths,
        [
            {"model_version_id": mdl_id, "model_family": base["model_family"], "param_layers": base["param_layers"],
             "features": base["features"], "hyperparams": hp, "calibration_version": cal_version,
             "coefficients_path": str(p), "artifact_sha256": sha, "param_summary": base.get("param_summary")},
            {"model_version_id": freq_id, "model_family": "class_frequency", "features": [],
             "hyperparams": dict(freq["hyperparams"]) if freq else {"class_frequency": base_art["references"]["class_frequency"]},
             "calibration_version": "none", "coefficients_path": str(p), "artifact_sha256": sha},
        ],
        base["scope"],
    )  # fmt: skip
    from sr.train import deploy

    deploy.enter_shadow(
        conn, mdl_id, requested_by, note=note or f"recalibration of {base_model_version_id} ({trigger})"
    )
    return RecalResult("created", mdl_id, run_id, cal_version, len(rows), groups)


def _base_meta(base: dict[str, Any]) -> bytes:
    """The base artifact's references (class frequency); a pickled gbdt keeps them in its dict."""
    from sr.forecast.run import _artifact

    raw = _artifact(base)
    if raw[:1] == b"{":
        return raw
    import pickle

    return json.dumps({"references": pickle.loads(raw)["references"]}).encode()


def _code() -> str:
    from sr.train.train import _code_version

    return _code_version()
