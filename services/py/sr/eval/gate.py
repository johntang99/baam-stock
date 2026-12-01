"""Deployment gate (DP 3.06; D-21; config/gates/<version>.yaml; AC-19, AC-21; OQ-72).

Reads every threshold from the gate config; nothing is hard-coded here. A failed condition is named after its
threshold (e.g. coverage_drop_gt_10pp, holdout_days_lt_60). The thresholds the submit / approve functions need are
copied into the evaluation (metrics.gate), so the database checks exactly what this evaluation was judged with.
Passing never deploys anything: it only allows a researcher to submit for a reviewer's approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sr.config import load
from sr.eval.compare import Comparison


@dataclass(frozen=True)
class GateOutcome:
    result: str  # pass | fail | inconclusive
    failed_conditions: list[str]
    meta: dict[str, Any]


def _num(x: float) -> str:
    return f"{x:g}".replace(".", "")


def gate_config(version: str = "gate-0.1") -> dict[str, Any]:
    cfg = load(f"gates/{version}")
    if cfg["gate_config_version"] != version:
        raise ValueError(f"config/gates/{version}.yaml declares {cfg['gate_config_version']}")
    return cfg


def apply_gate(comp: Comparison, param_layers: str | None = None, version: str = "gate-0.1") -> GateOutcome:
    cfg = gate_config(version)
    g = cfg[comp.target_id]
    failed: list[str] = []
    m = comp.metrics
    holdout_days = comp.subset_days.get("holdout", 0)
    shadow_days = comp.subset_days.get("shadow", 0)
    if holdout_days < int(g["holdout_sessions_min"]):
        failed.append(f"holdout_days_lt_{g['holdout_sessions_min']}")
    if "shadow" in comp.eval_subset and shadow_days < int(g["shadow_sessions_min"]):
        failed.append(f"shadow_days_lt_{g['shadow_sessions_min']}")
    cov = m["coverage"]
    if cov["candidate"] is not None and cov["comparator"] is not None:
        if (cov["comparator"] - cov["candidate"]) * 100 > float(g["max_coverage_drop_pp"]) + 1e-9:
            failed.append(f"coverage_drop_gt_{_num(float(g['max_coverage_drop_pp']))}pp")
    degraded: list[str] = []
    if comp.target_id == "regular_60m":
        hi = m["brier"]["ci95"][1]
        if hi is None or hi >= float(g["brier_paired_improvement_ci_upper_lt"]):
            failed.append(
                f"brier_ci_upper_not_below_{_num(float(g['brier_paired_improvement_ci_upper_lt']))}"
            )
        lim = float(g["max_key_group_degradation_brier"])
        for key, v in comp.groups.items():
            if key.split(":")[0] in g["key_groups"] and v["n"] >= int(g["key_group_min_rows"]):
                if (v["brier_paired_diff"] or 0) > lim:
                    degraded.append(key)
        if degraded:
            failed.append(f"key_group_degradation_gt_{_num(lim)}")
    else:
        hi = m["pinball_loss"]["ci95"][1]
        if hi is None or hi >= float(g["pinball_paired_improvement_ci_upper_lt"]):
            failed.append(
                f"pinball_ci_upper_not_below_{_num(float(g['pinball_paired_improvement_ci_upper_lt']))}"
            )
        lo_b, hi_b = (float(x) for x in g["p80_coverage_band"])
        c80 = m["interval_coverage_p80"]["candidate"]
        if c80 is None or not lo_b <= c80 <= hi_b:
            failed.append("p80_coverage_outside_band")
    if (
        param_layers == "market_sector_company"
        and cfg["company_offset"]["require_holdout_and_shadow_improvement"]
    ):
        key = "brier" if comp.target_id == "regular_60m" else "pinball_loss"
        for s in ("holdout", "shadow"):
            part = comp.by_subset.get(s)
            up = part[key]["ci95"][1] if part else None
            if up is None or up >= 0:
                failed.append(f"company_offset_{s}_not_improved")
    meta = {
        "version": version,
        "shadow_sessions_min": int(g["shadow_sessions_min"]),
        "holdout_sessions_min": int(g["holdout_sessions_min"]),
        "require_distinct_reviewer": bool(cfg["approval"]["require_distinct_reviewer"]),
        "allow_solo_review": bool(cfg["approval"].get("allow_solo_review", False)),
        "holdout_days": holdout_days,
        "shadow_days": shadow_days,
        "degraded_groups": degraded,
    }
    if failed:
        return GateOutcome("fail", failed, meta)
    if comp.common_coverage["n_common"] < int(g["min_common_rows"]):
        return GateOutcome("inconclusive", [f"n_common_lt_{g['min_common_rows']}"], meta)
    return GateOutcome("pass", [], meta)
