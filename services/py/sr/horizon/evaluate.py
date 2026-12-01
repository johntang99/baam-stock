"""Mid-horizon evaluation and gate (roadmap-0.3 §1.4; D-21 structure; config/gates/horizon-0.1.yaml; DP 5.07; AC-65,
AC-66; OQ-75).

- Rows: the holdout split's PRIMARY rows (one window every k sessions) scored by both models, plus settled shadow
  forecasts thinned to one every k sessions per security (overlapping windows are never counted twice).
- Blocks: calendar months (the paired comparison runs with month blocks; `n_independent_windows` is the number of
  distinct non-overlapping window starts on the common rows).
- Gate: holdout >= 504 sessions, shadow >= 63 settled sessions (also checked by the database on submit),
  independent windows >= 30 (fewer -> inconclusive: close_20d stays internal), Brier paired CI upper < 0, BSS vs
  class_frequency with CI lower > 0, coverage drop <= 10 pp, no key group worse by > 0.005.
One immutable model_evaluations row (gate_config_version horizon-0.1); passing only allows a submission.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.db import Conn
from sr.eval.compare import Comparison, compare_direction
from sr.eval.evaluation import EvaluationResult, shadow_rows, write_evaluation
from sr.eval.gate import GateOutcome, _num
from sr.eval.metrics import CLASSES
from sr.horizon.labels import sessions_of
from sr.horizon.train import load_model, month
from sr.train.train import design, load_dataset

VERSION = "horizon-0.1"


def gate_cfg() -> dict[str, Any]:
    c = load(f"gates/{VERSION}")
    if c["gate_config_version"] != VERSION:
        raise ValueError("gate config version mismatch")
    return dict(c)


def _proba(conn: Conn, model_version_id: str, rows: pd.DataFrame) -> np.ndarray:
    r = conn.execute("select model_family, hyperparams from model_versions where model_version_id = %s",
                     (model_version_id,)).fetchone()  # fmt: skip
    if r is None:
        raise KeyError(model_version_id)
    if r["model_family"] == "class_frequency":
        f = r["hyperparams"]["class_frequency"]
        return np.tile([float(f[c]) for c in CLASSES], (len(rows), 1))
    model, _ = load_model(conn, model_version_id)
    return np.asarray(model.proba(design(rows, model.features)))


def holdout_rows(
    conn: Conn, candidate: str, comparator: str, dataset_version_id: str
) -> tuple[pd.DataFrame, int]:
    """(primary holdout rows scored by both, number of holdout sessions in the dataset)."""
    _, f = load_dataset(conn, dataset_version_id)
    hold = f[f["exclusion"].isna() & (f["split"] == "holdout")]
    n_sessions = int(hold["session_date"].nunique())
    k = hold[hold["primary"].astype(bool)].reset_index(drop=True)
    if k.empty:
        return pd.DataFrame(), n_sessions
    pa, pb = _proba(conn, candidate, k), _proba(conn, comparator, k)
    return pd.DataFrame({
        "key": [f"{s}|{d}" for s, d in zip(k["security_id"], k["session_date"], strict=True)],
        "security_id": k["security_id"], "session_date": [str(d) for d in k["session_date"]], "subset": "holdout",
        "label": k["label"], "cand_p": list(pa), "comp_p": list(pb), "slot": None, "event_cluster": None, "has_event": None,
    }), n_sessions  # fmt: skip


def thin(rows: pd.DataFrame, k: int) -> pd.DataFrame:
    """One row every k sessions per security (first kept, fixed phase): non-overlapping windows."""
    if rows.empty or k <= 1:
        return rows
    out = []
    for _, g in rows.sort_values("session_date").groupby("security_id"):
        days = sorted(g["session_date"].unique())
        keep = set(days[::k])
        out.append(g[g["session_date"].isin(keep)])
    return pd.concat(out, ignore_index=True)


def apply_horizon_gate(
    comp: Comparison, rows: pd.DataFrame, holdout_sessions: int, shadow_sessions: int
) -> GateOutcome:
    c = gate_cfg()
    g = c["default"]
    m = comp.metrics
    failed: list[str] = []
    if holdout_sessions < int(g["holdout_sessions_min"]):
        failed.append(f"holdout_sessions_lt_{g['holdout_sessions_min']}")
    if "shadow" in comp.eval_subset and shadow_sessions < int(g["shadow_sessions_min"]):
        failed.append(f"shadow_days_lt_{g['shadow_sessions_min']}")
    cov = m["coverage"]
    if cov["candidate"] is not None and cov["comparator"] is not None:
        if (cov["comparator"] - cov["candidate"]) * 100 > float(g["max_coverage_drop_pp"]) + 1e-9:
            failed.append(f"coverage_drop_gt_{_num(float(g['max_coverage_drop_pp']))}pp")
    hi = m["brier"]["ci95"][1]
    if hi is None or hi >= float(g["brier_paired_improvement_ci_upper_lt"]):
        failed.append(f"brier_ci_upper_not_below_{_num(float(g['brier_paired_improvement_ci_upper_lt']))}")
    bss = m["brier_skill_score"]
    lo = None if bss.get("candidate_ci95") is None else bss["candidate_ci95"][0]
    if lo is None or lo <= float(g["bss_vs_class_frequency_ci_lower_gt"]):
        failed.append("bss_ci_lower_not_above_0")
    lim = float(g["max_key_group_degradation_brier"])
    degraded = [k for k, v in comp.groups.items() if k.split(":")[0] in g["key_groups"]
                and v["n"] >= int(g["key_group_min_rows"]) and (v["brier_paired_diff"] or 0) > lim]  # fmt: skip
    if degraded:
        failed.append(f"key_group_degradation_gt_{_num(lim)}")
    common = rows[rows["cand_p"].notna() & rows["comp_p"].notna()] if len(rows) else rows
    n_ind = int(common["window_start_key"].nunique()) if len(common) else 0
    meta = {"version": VERSION, "shadow_sessions_min": int(g["shadow_sessions_min"]),
            "holdout_sessions_min": int(g["holdout_sessions_min"]),
            "require_distinct_reviewer": bool(c["approval"]["require_distinct_reviewer"]),
        "allow_solo_review": bool(c["approval"].get("allow_solo_review", False)),
            "holdout_sessions": holdout_sessions, "shadow_days": shadow_sessions, "n_independent_windows": n_ind,
            "degraded_groups": degraded, "block": c["bootstrap"]["block"]}  # fmt: skip
    if failed:
        return GateOutcome("fail", failed, meta)
    if n_ind < int(g["min_independent_windows"]):
        return GateOutcome("inconclusive", [f"independent_windows_lt_{g['min_independent_windows']}"], meta)
    return GateOutcome("pass", [], meta)


def _bss_ci(rows: pd.DataFrame, freq: dict[str, float], seed: int) -> list[float | None]:
    from sr.eval.bootstrap import index_bootstrap

    c = rows[rows["cand_p"].notna()]
    if c.empty:
        return [None, None]
    y = c["label"].map({k: i for i, k in enumerate(CLASSES)}).to_numpy(dtype=int)
    oh = np.eye(3)[y]
    p = np.asarray(c["cand_p"].tolist(), dtype=float).reshape(-1, 3)
    bm, br = ((p - oh) ** 2).sum(axis=1), ((np.asarray([freq[k] for k in CLASSES]) - oh) ** 2).sum(axis=1)
    b = gate_cfg()["bootstrap"]
    _, lo, hi = index_bootstrap(len(y), list(c["session_date"]), lambda ix: float(1 - bm[ix].sum() / br[ix].sum())
                                if br[ix].sum() > 0 else float("nan"), seed, int(b["n_resamples"]), float(b["ci"]))  # fmt: skip
    return [round(lo, 6), round(hi, 6)]


def evaluate(
    conn: Conn,
    candidate: str,
    comparator: str,
    dataset_version_id: str | None,
    as_of: datetime,
    include_shadow: bool = True,
    seed: int = 20261130,
) -> EvaluationResult:
    m = conn.execute("select target_id::text t, training_run_id from model_versions where model_version_id = %s",
                     (candidate,)).fetchone()  # fmt: skip
    if m is None:
        raise KeyError(candidate)
    target, k = str(m["t"]), sessions_of(str(m["t"]))
    parts, hold_sessions = [], 0
    if dataset_version_id is not None:
        h, hold_sessions = holdout_rows(conn, candidate, comparator, dataset_version_id)
        parts.append(h)
    shadow_n = 0
    if include_shadow:
        s = shadow_rows(conn, candidate, target, as_of)
        shadow_n = int(s["session_date"].nunique()) if len(s) else 0
        parts.append(thin(s, k))
    parts = [p for p in parts if len(p)]
    if not parts:
        raise ValueError("nothing to evaluate: no holdout rows and no settled shadow forecasts")
    rows = pd.concat(parts, ignore_index=True)
    rows["window_start_key"] = rows["session_date"]
    blocked = rows.assign(
        session_date=[month(d) for d in rows["session_date"]]
    )  # month blocks for the bootstrap
    freq_row = conn.execute(
        "select hyperparams from model_versions where training_run_id = %s and model_family = 'class_frequency'",
        (m["training_run_id"],),
    ).fetchone()
    freq = (
        {c: float(freq_row["hyperparams"]["class_frequency"][c]) for c in CLASSES}
        if freq_row
        else {c: 1 / 3 for c in CLASSES}
    )
    comp = compare_direction(blocked, seed, freq, None, target)
    comp.metrics["brier_skill_score"]["candidate_ci95"] = _bss_ci(blocked, freq, seed + 11)
    comp.metrics["independent"] = {"windows_per_security_step": k, "block": "month"}
    gate = apply_horizon_gate(comp, rows, hold_sessions, shadow_n)
    return EvaluationResult(write_evaluation(conn, candidate, comparator, comp, gate, as_of), comp, gate)
