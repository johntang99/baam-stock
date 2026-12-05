"""Live scorecard of the daily horizon forecasts vs the class-frequency baseline (OQ-98). Read only.

For every settled horizon forecast (primary and shadow) as known at `as_of`: the model's Brier next to the Brier its
run's class_frequency baseline would have scored on the same outcome, per target x model and per security. The
paired difference (model - baseline; below 0 = better than the baseline) gets an origin-session block bootstrap CI
once `eval_fva.yaml min_settled_for_metrics` forecasts settled; fewer give counts and means only ("too few"). Shadow
models are also compared row by row with the primary forecast they ran next to.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

from sr.config import load
from sr.db import Conn
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES, brier
from sr.horizon.settle import HORIZON_ROWS
from sr.timeguard import ensure_utc


def _rows(conn: Conn, as_of: datetime) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        """select p.prediction_id, p.security_id, p.target_row_id, p.is_primary, p.shadow_of_prediction_id,
                  p.probabilities, p.published_at, p.locked->>'model_version_id' model_version_id,
                  bm.hyperparams->'class_frequency' class_frequency, s.outcome_class, s.hit, s.brier
             from predictions p join prediction_runs r using (run_id)
             join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
             left join model_versions bm on bm.model_version_id = r.baseline_model_version_id
            where p.target_row_id = any(%s) and s.settled_at <= %s and s.invalid_reason is null
              and s.outcome_class is not null and p.probabilities is not null""",
        (list(HORIZON_ROWS), as_of),
    ).fetchall()]  # fmt: skip


def _summary(rows: list[dict[str, Any]], min_n: int, seed: int) -> dict[str, Any]:
    m = np.asarray([float(r["brier"]) for r in rows])
    has_base = [r for r in rows if r["class_frequency"]]
    out: dict[str, Any] = {
        "n": len(rows),
        "sessions": len({r["published_at"].date() for r in rows}),
        "hit_rate": round(float(np.mean([bool(r["hit"]) for r in rows])), 4),
        "brier": round(float(m.mean()), 4),
        "brier_baseline": None,
        "diff_vs_baseline": None,
        "ci95": None,
        "verdict": "too few" if len(rows) < min_n else None,
    }
    if len(has_base) != len(rows) or not rows:
        return out
    b = np.asarray(
        [brier({c: float(r["class_frequency"][c]) for c in CLASSES}, r["outcome_class"]) for r in rows]
    )
    d = m - b
    out |= {"brier_baseline": round(float(b.mean()), 4), "diff_vs_baseline": round(float(d.mean()), 4)}
    if len(rows) >= min_n:
        keys = [r["published_at"].date() for r in rows]
        _, lo, hi = index_bootstrap(len(rows), keys, lambda ix: float(d[ix].mean()), seed, 2000, 0.95)
        out["ci95"] = [round(lo, 4), round(hi, 4)]
        out["verdict"] = "better" if hi < 0 else "worse" if lo > 0 else "no difference"
    return out


def scorecard(conn: Conn, as_of: datetime, seed: int = 20261205) -> dict[str, Any]:
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    min_n = int(load("eval_fva")["min_settled_for_metrics"])
    rows = _rows(conn, t)
    by_model: dict[tuple[str, str, bool], list[dict[str, Any]]] = defaultdict(list)
    by_sec: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        target = HORIZON_ROWS[r["target_row_id"]]
        by_model[(target, r["model_version_id"], bool(r["is_primary"]))].append(r)
        if r["is_primary"]:
            by_sec[(target, r["security_id"])].append(r)
    primary = {r["prediction_id"]: r for r in rows if r["is_primary"]}
    pairs: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        p = primary.get(r["shadow_of_prediction_id"] or "")
        if p is not None:
            pairs[(HORIZON_ROWS[r["target_row_id"]], r["model_version_id"])].append(
                float(r["brier"]) - float(p["brier"])
            )
    return {
        "as_of": t.isoformat(),
        "min_settled_for_ci": min_n,
        "models": [
            {"target_id": k[0], "model_version_id": k[1], "role": "primary" if k[2] else "shadow"}
            | _summary(v, min_n, seed)
            for k, v in sorted(by_model.items())
        ],  # fmt: skip
        "securities": [
            {"target_id": k[0], "security_id": k[1]} | _summary(v, min_n, seed)
            for k, v in sorted(by_sec.items())
        ],
        "shadow_vs_primary": [
            {
                "target_id": k[0],
                "shadow_model_version_id": k[1],
                "n": len(v),
                "mean_brier_diff": round(float(np.mean(v)), 4),
            }
            for k, v in sorted(pairs.items())
        ],  # fmt: skip
    }
