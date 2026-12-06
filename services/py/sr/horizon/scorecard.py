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
                  bm.hyperparams->'class_frequency' class_frequency, s.outcome_class, s.hit, s.brier,
                  p.interval, s.relative_return_pp
             from predictions p join prediction_runs r using (run_id)
             join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
             left join model_versions bm on bm.model_version_id = r.baseline_model_version_id
            where p.target_row_id = any(%s) and s.settled_at <= %s and s.invalid_reason is null
              and s.outcome_class is not null and p.probabilities is not null""",
        (list(HORIZON_ROWS), as_of),
    ).fetchall()]  # fmt: skip


def _ci(d: np.ndarray, keys: list[Any], seed: int) -> tuple[float, float]:
    """95 % CI of the mean of d, origin-session block bootstrap."""
    _, lo, hi = index_bootstrap(len(d), keys, lambda ix: float(d[ix].mean()), seed, 2000, 0.95)
    return lo, hi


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
        lo, hi = _ci(d, keys, seed)
        out["ci95"] = [round(lo, 4), round(hi, 4)]
        out["verdict"] = "better" if hi < 0 else "worse" if lo > 0 else "no difference"
    return out


def _pinball(y: float, q: dict[str, Any]) -> float:
    lv = load("horizon")["model"]["interval_quantiles"]
    return float(
        np.mean([max(lv[k] * (y - float(v)), (lv[k] - 1) * (y - float(v))) for k, v in q.items() if k in lv])
    )


def _intervals(rows: list[dict[str, Any]], min_n: int, seed: int) -> list[dict[str, Any]]:
    """OQ-100: per target x model, the interval's mean pinball loss (p10 / p50 / p90) and p10-p90 coverage; for
    move-model intervals also the paired difference vs the sigma-h reference stored with the same forecast."""
    by: dict[tuple[str, str, bool], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["interval"] and r["relative_return_pp"] is not None:
            by[(HORIZON_ROWS[r["target_row_id"]], r["model_version_id"], bool(r["is_primary"]))].append(r)
    out = []
    for (target, mid, prim), g in sorted(by.items()):
        y = [float(r["relative_return_pp"]) for r in g]
        q = [r["interval"]["quantiles"] for r in g]
        loss = np.asarray([_pinball(v, qq) for v, qq in zip(y, q, strict=True)])
        cov = np.mean([float(qq["p10"]) <= v <= float(qq["p90"]) for v, qq in zip(y, q, strict=True)])
        e: dict[str, Any] = {"target_id": target, "model_version_id": mid, "role": "primary" if prim else "shadow",
                             "method": g[0]["interval"].get("method", "sigma_h_multipliers"), "n": len(g),
                             "pinball_loss": round(float(loss.mean()), 4), "coverage_p10_p90": round(float(cov), 4)}  # fmt: skip
        refs = [r["interval"].get("reference") for r in g]
        if all(refs):
            d = loss - np.asarray([_pinball(v, rr["quantiles"]) for v, rr in zip(y, refs, strict=True)])
            e |= {"diff_vs_sigma_h": round(float(d.mean()), 4), "ci95": None,
                  "verdict": "too few" if len(g) < min_n else None}  # fmt: skip
            if len(g) >= min_n:
                keys = [r["published_at"].date() for r in g]
                lo, hi = _ci(d, keys, seed)
                e |= {"ci95": [round(lo, 4), round(hi, 4)],
                      "verdict": "better" if hi < 0 else "worse" if lo > 0 else "no difference"}  # fmt: skip
        out.append(e)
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
        "intervals": _intervals(rows, min_n, seed),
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
