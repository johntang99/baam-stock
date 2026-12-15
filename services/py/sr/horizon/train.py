"""Mid-horizon training (DP 5.06; config/horizon.yaml model; OQ-75).

Same model family as the intraday market layer (L2 multinomial logit, sr.train.train.fit_logit) on hz-0.1 features,
calibrated on the calibration split only (sr.train.calibrate), with the train-split class frequencies as the D-30
reference. Targets with `interval: true` also get interval multipliers: quantiles of relative_pp / sigma on the
calibration split, so the displayed p10 / p50 / p90 = multiplier x sigma-h at forecast time. Metrics on the
validation and holdout splits use the PRIMARY (non-overlapping) rows, Brier and BSS vs class_frequency with a
calendar-month block bootstrap CI. One training run registers the model and its class_frequency baseline
(status candidate, like every model); nothing deploys.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load, repo_root
from sr.db import Conn, jsonb
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.horizon.features import names
from sr.ids import new_id
from sr.train.calibrate import Calibrator
from sr.train.train import (
    MarketLogit,
    Metric,
    _code_version,
    design,
    fit_logit,
    load_dataset,
    register_models,
)


@dataclass(frozen=True)
class HorizonTraining:
    training_run_id: str
    model_version_id: str
    baseline_model_version_id: str
    metrics: list[Metric]
    reused: bool = False


def month(d: Any) -> str:
    return str(d)[:7]


def _y(f: pd.DataFrame) -> np.ndarray:
    return f["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy(dtype=int)


def scores(
    p: np.ndarray, y: np.ndarray, freq: dict[str, float], blocks: list[str], seed: int
) -> list[tuple[str, str | None, float, float, float]]:
    """Brier and BSS vs class_frequency on these rows, month-block CIs (sr.horizon.evaluate uses the same blocks)."""
    b = load("gates/horizon-0.1")["bootstrap"]
    oh = np.eye(3)[y]
    bm = ((p - oh) ** 2).sum(axis=1)
    ref = np.asarray([freq[c] for c in CLASSES])
    br = ((ref - oh) ** 2).sum(axis=1)
    n, lvl = int(b["n_resamples"]), float(b["ci"])
    e1, l1, h1 = index_bootstrap(len(y), blocks, lambda ix: float(bm[ix].mean()), seed, n, lvl)
    e2, l2, h2 = index_bootstrap(
        len(y), blocks, lambda ix: float(1 - bm[ix].sum() / br[ix].sum()) if br[ix].sum() > 0 else float("nan"), seed + 1, n, lvl
    )  # fmt: skip
    return [("brier", None, e1, l1, h1), ("brier_skill_score", "class_frequency", e2, l2, h2)]


def train(
    conn: Conn,
    dataset_version_id: str,
    seed: int = 20261130,
    out_dir: Path | None = None,
    now: datetime | None = None,
    feature_set: str | None = None,
    move_model: bool = False,
    flat_from_range: bool = False,
) -> HorizonTraining:
    """`feature_set`: None / hz-0.1 (default) or hz-0.2 (+ earnings timing; the dataset must carry its columns).
    `move_model`: also fit the mv-0.1 move-size model (sr.horizon.move; OQ-100) into the artifact — the forecast
    then sets the interval from it (every target) and keeps the sigma-h interval as the reference.
    `flat_from_range`: fr-0.1 (OQ-114, PDCA cycle 1): also store the calibration-split distribution of |y / scale| so
    the forecast sets P(flat) = P(|y| <= band) from the move model (sr.horizon.move.flat_probability). Needs
    `move_model`. Such models are SHADOW ONLY: primary_model() never picks them."""
    if flat_from_range and not move_model:
        raise ValueError(
            "flat_from_range needs move_model (the flat probability comes from the move-size model)"
        )
    c = load("horizon")
    mc = c["model"]
    ds_row, frame = load_dataset(conn, dataset_version_id)
    target = str(ds_row["target_id"])
    tcfg = next(t for t in c["targets"] if t["target_id"] == target)
    hashed = (
        {
            "horizon": c["version"],
            "model": mc,
            "features": c["features"],
            "dataset": dataset_version_id,
            "seed": seed,
            "calibration": load("train")[
                "calibration"
            ],  # the calibrator settings shape the model too (OQ-83)
        }
        | (
            {"feature_set": feature_set, "feature_sets": c["feature_sets"]}
            if feature_set not in (None, c["features"]["feature_set_version"])
            else {}
        )
        | ({"move_model": c["move_model"]} if move_model else {})
        | ({"flat_model": c["flat_model"]} if flat_from_range else {})
    )
    config_hash = hashlib.sha256(json.dumps(hashed, sort_keys=True, default=str).encode()).hexdigest()
    key = f"hz|{dataset_version_id}|{config_hash}"
    prior = conn.execute(
        "select training_run_id, artifact_paths from training_runs where idempotency_key = %s", (key,)
    ).fetchone()
    if prior is not None:
        ap = prior["artifact_paths"]
        return HorizonTraining(
            prior["training_run_id"], ap["model_version_id"], ap["baseline_model_version_id"], [], True
        )
    kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
    feats = names(feature_set)
    missing = [n for n in feats if f"f_{n}" not in kept.columns]
    if missing:
        raise ValueError(
            f"dataset {dataset_version_id} has no columns for {missing} (build it with --filings)"
        )
    tr = kept[kept["split"] == "train"]
    model: MarketLogit = fit_logit(tr, feats, float(mc["C"]), int(mc["max_iter"]), seed)
    model.hyperparams = {"target_id": target, "horizon": c["version"], "feature_set_version": feature_set or c["features"]["feature_set_version"],
                         "C": float(mc["C"])}  # fmt: skip
    cal = kept[kept["split"] == "calibration"]
    raw = model.raw_proba(design(cal, feats)) if len(cal) else np.zeros((0, 3))
    method = str(mc.get("calibration", "isotonic"))  # OQ-98: platt for models trained from 2026-12-05
    if method not in ("isotonic", "platt"):
        raise ValueError(f"horizon.yaml model.calibration must be isotonic or platt, not {method!r}")
    iso_min = int(load("train")["calibration"]["isotonic_min_rows"]) if method == "isotonic" else 2**62
    model.calibrator = Calibrator.fit(
        raw, _y(cal), iso_min, float(load("train")["calibration"].get("prob_floor", 0.0))
    )
    freq = {k: float((tr["label"] == k).mean()) for k in CLASSES}
    interval = None
    if tcfg["interval"] and len(cal):
        z = (cal["relative_pp"].astype(float) / cal["sigma_hat_pp"].astype(float)).to_numpy()
        interval = {q: round(float(np.quantile(z, lvl)), 6) for q, lvl in mc["interval_quantiles"].items()}
    move = None
    flat: dict[str, Any] | None = None
    if move_model:
        from sr.evidence.filings import calendar_path, event_times_from_calendar
        from sr.horizon import move as mv
        from sr.horizon.labels import sessions_of

        if not calendar_path().exists():
            raise FileNotFoundError(f"{calendar_path()} missing: the move model needs the filing calendar")
        times = event_times_from_calendar(pd.read_parquet(calendar_path()))
        kept = mv.add_training_inputs(conn, kept, sessions_of(target), times, now or datetime.now(UTC))
        tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
        move = mv.fit(tr, cal, mc["interval_quantiles"])
        if flat_from_range:
            flat = mv.fit_flat(move, cal)
        if interval is None and len(cal):  # the sigma-h reference interval for every target (1d too)
            z = (cal["relative_pp"].astype(float) / cal["sigma_hat_pp"].astype(float)).to_numpy()
            interval = {
                q: round(float(np.quantile(z, lvl)), 6) for q, lvl in mc["interval_quantiles"].items()
            }
    metrics: list[Metric] = []
    for subset in ("validation", "holdout"):
        part = kept[(kept["split"] == subset) & kept["primary"].astype(bool)]
        if not len(part):
            continue
        p = model.proba(design(part, feats))
        for name, ref, e, lo, hi in scores(p, _y(part), freq, [month(d) for d in part["session_date"]], seed):
            metrics.append(Metric(subset, "all", name, float(e), ref, float(lo), float(hi), len(part)))
        metrics.append(Metric(subset, "all", "n_effective", float(len(part)), None, None, None, len(part)))
        if move is not None and interval is not None:
            metrics += _interval_metrics(subset, part, move, interval, seed)
    run_id, mdl_id, base_id = new_id("tr"), new_id("mdl"), new_id("mdl")
    d = (out_dir or repo_root() / load("train")["output_dir"]) / run_id
    d.mkdir(parents=True, exist_ok=True)
    art = {"model_version_id": mdl_id, "target_id": target, "dataset_version_id": dataset_version_id, "training_run_id": run_id,
           "horizon": c["version"], "references": {"class_frequency": freq}, "interval_multipliers": interval} | ({"move_model": move} if move else {}) | ({"flat_model": flat} if flat else {}) | model.to_dict()  # fmt: skip
    path = d / "horizon_logit.json"
    path.write_text(json.dumps(art, indent=2, sort_keys=True) + "\n")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    paths = {
        "horizon_logit": str(path),
        "sha256": sha,
        "model_version_id": mdl_id,
        "baseline_model_version_id": base_id,
    }
    t = now or datetime.now(UTC)
    conn.execute(
        """insert into training_runs (training_run_id, dataset_version_id, trigger, parent_model_version_id, code_version,
               config_hash, random_seed, status, stage, started_at, finished_at, artifact_paths, idempotency_key)
           values (%s, %s, 'manual', null, %s, %s, %s, 'completed', 'horizon', %s, %s, %s, %s)""",
        (run_id, dataset_version_id, _code_version(), config_hash, seed, t, t, jsonb(paths), key),
    )
    cal_version = f"cal_{model.calibrator.method}_{run_id}"
    register_models(conn, run_id, target, paths, [
        {"model_version_id": mdl_id, "model_family": "market_logit", "features": feats, "hyperparams": model.hyperparams | {"interval_multipliers": interval} | ({"move_model": move["version"]} if move else {}) | ({"flat_model": flat["version"]} if flat else {}),
         "calibration_version": cal_version, "coefficients_path": str(path), "artifact_sha256": sha},
        {"model_version_id": base_id, "model_family": "class_frequency", "features": [], "hyperparams": {"class_frequency": freq},
         "calibration_version": "none", "coefficients_path": str(path), "artifact_sha256": sha},
    ])  # fmt: skip
    for seq, m in enumerate(metrics):
        conn.execute(
            """insert into training_run_metrics (training_run_id, seq, stage, iteration, subset, target_id, group_key,
                   metric, reference_model, ci95_low, ci95_high, value, denominator, recorded_at)
               values (%s, %s, 'evaluating', null, %s::metric_subset, %s::target_id, %s, %s::metric_name,
                       %s::reference_model, %s, %s, %s, %s, %s)""",
            (run_id, seq, m.subset, target, m.group_key, m.metric, m.reference_model, m.ci95_low, m.ci95_high, m.value,
             m.denominator, t),
        )  # fmt: skip
    return HorizonTraining(run_id, mdl_id, base_id, metrics)


def _interval_metrics(
    subset: str, part: pd.DataFrame, move: dict[str, Any], ref: dict[str, float], seed: int
) -> list[Metric]:
    """Mean pinball loss (p10 / p50 / p90) and p10-p90 coverage of the move model (group interval:mv-0.1) and of the
    sigma-h reference (group interval:sigma_h), month-block CIs, rows where the move model has every input."""
    from sr.horizon import move as mv

    b = load("gates/horizon-0.1")["bootstrap"]
    s = mv.scale(move, part, part["sigma_hat_pp"])
    ok = np.isfinite(s)
    y = part["relative_pp"].astype(float).to_numpy()[ok]
    blocks = [month(d) for d in part["session_date"].to_numpy()[ok]]
    out: list[Metric] = []
    lvls = load("horizon")["model"]["interval_quantiles"]
    for group, sc, mult in (("interval:" + move["version"], s[ok], move["multipliers"]),
                            ("interval:sigma_h", part["sigma_hat_pp"].astype(float).to_numpy()[ok], ref)):  # fmt: skip
        loss = np.mean(
            [np.maximum(lvls[q] * (y - m * sc), (lvls[q] - 1) * (y - m * sc)) for q, m in mult.items()],
            axis=0,
        )
        cov = ((y >= mult["p10"] * sc) & (y <= mult["p90"] * sc)).astype(float)
        for name, v in (("pinball_loss", loss), ("interval_coverage", cov)):

            def mean_of(ix: np.ndarray, v: np.ndarray = v) -> float:
                return float(v[ix].mean())

            e, lo, hi = index_bootstrap(
                len(v),
                blocks,
                mean_of,
                seed,
                int(b["n_resamples"]),
                float(b["ci"]),
            )
            out.append(Metric(subset, group, name, float(e), None, float(lo), float(hi), int(ok.sum())))
    return out


def load_model(conn: Conn, model_version_id: str) -> tuple[Any, dict[str, Any]]:
    """(model, artifact) — the artifact's SHA-256 is checked (sr.forecast.run.direction_from_row)."""
    from sr.forecast.run import _artifact, direction_from_row

    r = conn.execute(
        "select * from model_versions where model_version_id = %s", (model_version_id,)
    ).fetchone()
    if r is None:
        raise KeyError(model_version_id)
    model, _ = direction_from_row(conn, dict(r))
    return model, json.loads(_artifact(dict(r)))
