"""Candidate vs comparator on the same sample (DP 3.04; S3 §8.4; DC model_evaluations; D-21, D-30; OQ-72).

Input: one row per ELIGIBLE forecast point (a settled outcome exists), with what each model said there or None when
it abstained. Headline metrics are computed only on the COMMON rows (both models forecast): comparing hit rates over
each model's own covered rows is not a valid comparison (S3 §8.4). Coverage is reported per model over the eligible
rows. Every paired difference (candidate − comparator) gets a 95 % CI from a block bootstrap whose unit is the event
cluster for rows in one (merged across securities when the shocks are minutes apart) and the trading day otherwise.

Direction rows: key, security_id, session_date, subset (holdout | shadow), label, cand_p, comp_p, and optionally
slot, event_cluster, has_event. Move rows: the same with label_value, cand_q, comp_q and optionally har_q.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.eval.bootstrap import block_keys, index_bootstrap, merge_macro_clusters, n_clusters
from sr.eval.calibration import confusion, max_gap, reliability
from sr.eval.metrics import CLASSES

QUANTS = {"p50": 0.5, "p80": 0.8, "p90": 0.9}


@dataclass
class Comparison:
    target_id: str
    eval_subset: str
    common_coverage: dict[str, int]
    metrics: dict[str, Any]
    n_independent_days: int
    n_event_clusters: int
    subset_days: dict[str, int] = field(default_factory=dict)
    by_subset: dict[str, dict[str, Any]] = field(default_factory=dict)
    groups: dict[str, dict[str, Any]] = field(default_factory=dict)


def _bs() -> tuple[int, float]:
    b = load("gates/gate-0.1")["bootstrap"]
    return int(b["n_resamples"]), float(b["ci"])


def _r(x: float) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), 6)


def _onehot(y: np.ndarray, k: int = 3) -> np.ndarray:
    o = np.zeros((len(y), k))
    o[np.arange(len(y)), y] = 1.0
    return o


def _paired(a: np.ndarray, b: np.ndarray, keys: list[str], seed: int) -> dict[str, Any]:
    n, lvl = _bs()
    d = a - b
    est, lo, hi = index_bootstrap(len(d), keys, lambda ix: float(d[ix].mean()), seed, n, lvl)
    return {
        "candidate": _r(a.mean()),
        "comparator": _r(b.mean()),
        "paired_diff": _r(est),
        "ci95": [_r(lo), _r(hi)],
    }


def _prepare(
    rows: pd.DataFrame, cluster_first_known: dict[str, Any] | None
) -> tuple[pd.DataFrame, list[str], dict[str, str]]:
    r = rows.reset_index(drop=True).copy()
    for c in ("event_cluster", "slot", "has_event"):
        if c not in r:
            r[c] = None
    window = float(load("gates/gate-0.1")["bootstrap"]["macro_shock_merge_min"])
    merged = merge_macro_clusters(cluster_first_known or {}, window)
    keys = block_keys(r["session_date"].astype(str).tolist(), r["event_cluster"].tolist(), merged)
    return r, keys, merged


def _coverage(rows: pd.DataFrame, cand: str, comp: str) -> tuple[pd.Series, dict[str, int]]:
    has_c, has_k = rows[cand].notna(), rows[comp].notna()
    common = has_c & has_k
    cov = {
        "n_eligible": len(rows),
        "n_candidate": int(has_c.sum()),
        "n_comparator": int(has_k.sum()),
        "n_common": int(common.sum()),
    }
    return common, cov


def _days(rows: pd.DataFrame) -> dict[str, int]:
    return {str(s): int(g["session_date"].astype(str).nunique()) for s, g in rows.groupby("subset")}


def compare_direction(
    rows: pd.DataFrame,
    seed: int,
    class_frequency: dict[str, float],
    cluster_first_known: dict[str, Any] | None = None,
    target_id: str = "regular_60m",
) -> Comparison:
    rows, keys_all, merged = _prepare(rows, cluster_first_known)
    common, cov = _coverage(rows, "cand_p", "comp_p")
    c = rows[common].reset_index(drop=True)
    keys = [k for k, m in zip(keys_all, common, strict=True) if m]
    y = (
        c["label"].map({k: i for i, k in enumerate(CLASSES)}).to_numpy(dtype=int)
        if len(c)
        else np.zeros(0, dtype=int)
    )
    pc = np.asarray(c["cand_p"].tolist(), dtype=float).reshape(-1, 3)
    pk = np.asarray(c["comp_p"].tolist(), dtype=float).reshape(-1, 3)
    oh = _onehot(y)
    bc, bk = ((pc - oh) ** 2).sum(axis=1), ((pk - oh) ** 2).sum(axis=1)
    hc, hk = (pc.argmax(axis=1) == y).astype(float), (pk.argmax(axis=1) == y).astype(float)
    lc = -np.log(np.clip(pc[np.arange(len(y)), y], 1e-15, 1)) if len(y) else np.zeros(0)
    lk = -np.log(np.clip(pk[np.arange(len(y)), y], 1e-15, 1)) if len(y) else np.zeros(0)
    ref = np.asarray([class_frequency[k] for k in CLASSES])
    br = ((ref - oh) ** 2).sum(axis=1)
    n, lvl = _bs()

    def bss_diff(ix: np.ndarray) -> float:
        s = br[ix].sum()
        return float((bk[ix].sum() - bc[ix].sum()) / s) if s > 0 else float("nan")

    est, lo, hi = index_bootstrap(len(y), keys, bss_diff, seed + 3, n, lvl)
    metrics: dict[str, Any] = {
        "hit_rate": _paired(hc, hk, keys, seed),
        "brier": _paired(bc, bk, keys, seed + 1),
        "log_loss": _paired(lc, lk, keys, seed + 2),
        "coverage": {
            "candidate": _r(cov["n_candidate"] / cov["n_eligible"]) if cov["n_eligible"] else None,
            "comparator": _r(cov["n_comparator"] / cov["n_eligible"]) if cov["n_eligible"] else None,
        },
        "brier_skill_score": {
            "reference_model": "class_frequency",
            "reference_brier": _r(br.mean()) if len(br) else None,
            "candidate": _r(1 - bc.sum() / br.sum()) if br.sum() > 0 else None,
            "comparator": _r(1 - bk.sum() / br.sum()) if br.sum() > 0 else None,
            "paired_diff": _r(est),
            "ci95": [_r(lo), _r(hi)],
        },
    }
    bins = int(load("train")["metrics"]["ece_bins"])
    cc, ck = reliability(pc, y, bins), reliability(pk, y, bins)
    metrics["calibration"] = {
        "candidate": cc,
        "comparator": ck,
        "max_gap": {"candidate": max_gap(cc), "comparator": max_gap(ck)},
    }
    metrics["confusion"] = {"candidate": confusion(pc, y), "comparator": confusion(pk, y)}
    groups: dict[str, dict[str, Any]] = {}
    for col, prefix in (
        ("security_id", "security"),
        ("slot", "slot"),
        ("has_event", "has_event"),
        ("subset", "subset"),
    ):
        for g, idx in c.groupby(c[col].astype(str)).indices.items() if len(c) else []:
            if g in ("None", "nan"):
                continue
            ix = np.asarray(idx)
            groups[f"{prefix}:{g}".lower()] = {
                "n": len(ix),
                "brier_candidate": _r(bc[ix].mean()),
                "brier_comparator": _r(bk[ix].mean()),
                "brier_paired_diff": _r((bc[ix] - bk[ix]).mean()),
                "hit_rate_candidate": _r(hc[ix].mean()),
                "hit_rate_comparator": _r(hk[ix].mean()),
            }
    by_subset = {}
    for s, idx in c.groupby("subset").indices.items() if len(c) else []:
        ix = np.asarray(idx)
        by_subset[str(s)] = {"n": len(ix), "brier": _paired(bc[ix], bk[ix], [keys[i] for i in ix], seed + 7)}
    metrics["groups"] = groups
    metrics["by_subset"] = by_subset
    subsets = sorted(
        rows["subset"].astype(str).unique(),
        key=lambda x: ("holdout", "shadow").index(x) if x in ("holdout", "shadow") else 9,
    )
    return Comparison(
        target_id,
        "+".join(subsets),
        cov,
        metrics,
        int(c["session_date"].astype(str).nunique()) if len(c) else 0,
        n_clusters(c["event_cluster"].tolist(), merged),
        _days(c) if len(c) else {},
        by_subset,
        groups,
    )


def _pinball(q: np.ndarray, y: np.ndarray, tau: float) -> np.ndarray:
    d = y - q
    return np.asarray(np.maximum(tau * d, (tau - 1) * d))


def compare_move(
    rows: pd.DataFrame,
    seed: int,
    cluster_first_known: dict[str, Any] | None = None,
    target_id: str = "regular_60m_move",
) -> Comparison:
    """|relative move| quantiles. Interval = [0, p80] / [0, p90] (one-sided, as on the page); width = p80 / p90."""
    rows, keys_all, merged = _prepare(rows, cluster_first_known)
    common, cov = _coverage(rows, "cand_q", "comp_q")
    c = rows[common].reset_index(drop=True)
    keys = [k for k, m in zip(keys_all, common, strict=True) if m]
    y = c["label_value"].astype(float).to_numpy() if len(c) else np.zeros(0)

    def q(col: str, name: str, frame: pd.DataFrame = c) -> np.ndarray:
        return np.asarray([float(d[name]) for d in frame[col]], dtype=float) if len(frame) else np.zeros(0)

    pin_c = sum(_pinball(q("cand_q", k), y, t) for k, t in QUANTS.items()) / len(QUANTS)
    pin_k = sum(_pinball(q("comp_q", k), y, t) for k, t in QUANTS.items()) / len(QUANTS)
    metrics: dict[str, Any] = {
        "pinball_loss": _paired(np.asarray(pin_c), np.asarray(pin_k), keys, seed),
        "coverage": {
            "candidate": _r(cov["n_candidate"] / cov["n_eligible"]) if cov["n_eligible"] else None,
            "comparator": _r(cov["n_comparator"] / cov["n_eligible"]) if cov["n_eligible"] else None,
        },
    }
    for lv in ("p80", "p90"):
        metrics[f"interval_coverage_{lv}"] = _paired(
            (y <= q("cand_q", lv)).astype(float), (y <= q("comp_q", lv)).astype(float), keys, seed + 1
        )
        metrics[f"interval_width_{lv}"] = _paired(q("cand_q", lv), q("comp_q", lv), keys, seed + 2)
    if "har_q" in c and len(c) and c["har_q"].notna().all():
        har80 = q("har_q", "p80")
        over = (
            (metrics["interval_width_p80"]["candidate"] or 0) / float(har80.mean()) - 1
            if har80.mean() > 0
            else 0
        )
        lim = float(load("gates/gate-0.1")["regular_60m_move"]["max_width_over_har_pct"]) / 100
        metrics["interval_width_vs_har"] = {
            "har_p80_width": _r(har80.mean()),
            "over_pct": _r(over * 100),
            "too_wide": bool(over > lim),
        }
    by_subset = {}
    for s, idx in c.groupby("subset").indices.items() if len(c) else []:
        ix = np.asarray(idx)
        by_subset[str(s)] = {
            "n": len(ix),
            "pinball_loss": _paired(
                np.asarray(pin_c)[ix], np.asarray(pin_k)[ix], [keys[i] for i in ix], seed + 7
            ),
        }
    metrics["by_subset"] = by_subset
    subsets = sorted(rows["subset"].astype(str).unique())
    return Comparison(
        target_id,
        "+".join(subsets),
        cov,
        metrics,
        int(c["session_date"].astype(str).nunique()) if len(c) else 0,
        n_clusters(c["event_cluster"].tolist(), merged),
        _days(c) if len(c) else {},
        by_subset,
        {},
    )
