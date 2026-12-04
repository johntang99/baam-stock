"""Stage 6 · training (DP 3.08; MP §3 A row 6; D-36; AC-33; OQ-73).

The new security joins the training pool (the securities already covered, `training.pool_tiers`). One dataset version
is built for the pool, then two models are trained on it:
- `market_sector` — market + sector layers only (`param_policy = market_sector_only`, S3 §8.2): the model that goes on;
- `market_sector_company` — the company offset candidate, which is only ever enabled after it improves on the
  sector model in the holdout AND in shadow (D-36; decided in stage 7).
The sector model is evaluated against the live model on the holdout (common rows, paired bootstrap, gate-0.1 minus
the shadow part, which stage 7 adds). Passing puts both models in shadow; failing blocks with every condition.
Nothing here deploys: a reviewer approves at the end of stage 7.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn
from sr.eval.evaluation import evaluate_candidate
from sr.train import dataset as ds
from sr.train import deploy
from sr.train.train import run_training


@dataclass
class TrainInputs:
    provider: Any = None  # market-data provider for the pool's dataset (synthetic until D-13)
    rows: pd.DataFrame | None = (
        None  # candidate rows built earlier with the same arguments (tests, re-splits)
    )
    event_times: pd.DataFrame | None = None  # None: the events known in the database
    out_dir: Path | None = None  # datasets / artifacts (default: config output dirs)
    seed: int | None = None


@dataclass(frozen=True)
class StageResult:
    items: dict[str, tuple[str, dict[str, Any]]]  # checklist item -> (status, detail)
    columns: dict[str, Any]  # onboarding_requests columns to write
    reasons: list[str]  # non-empty -> block
    waiting: str | None = None  # a reason to wait (nothing failed)


def cfg() -> dict[str, Any]:
    return dict(load("onboarding")["training"])


def pool(conn: Conn, security_id: str) -> list[str]:
    tiers = list(cfg()["pool_tiers"])
    rows = conn.execute(
        "select security_id from securities where coverage_tier::text = any(%s) order by security_id",
        (tiers,),
    ).fetchall()
    return sorted({r["security_id"] for r in rows} | {security_id})


def live_direction_model(conn: Conn) -> str | None:
    """The model the new one must beat: the active deployment, else the newest market-layer direction model (the
    one the pipeline uses before anything is deployed)."""
    target = str(cfg()["target_id"])
    dep = deploy.deployed_model(conn, target)
    if dep:
        return dep
    r = conn.execute(
        """select model_version_id from model_versions where target_id = %s::target_id and param_layers = 'market'
              and model_family in ('market_logit', 'market_event_logit', 'gbdt')
              and status not in ('rejected', 'rolled_back') order by model_version_id desc limit 1""",
        (target,),
    ).fetchone()
    return None if r is None else str(r["model_version_id"])


def window(now: datetime) -> tuple[Any, Any]:
    """`lookback_sessions` open sessions ending with the last one that closed before `now`."""
    cal = get_calendar()
    s = cal.session(now.date())
    end = s if (s.close_at is not None and s.close_at <= now) else cal.previous_open_session(now.date())
    start = end
    for _ in range(int(cfg()["lookback_sessions"]) - 1):
        start = cal.previous_open_session(start.session_date)
    return start.session_date, end.session_date


def _group(comp_groups: dict[str, Any], security_id: str) -> dict[str, Any] | None:
    g = comp_groups.get(f"security:{security_id}")
    return None if g is None else dict(g)


def run(
    conn: Conn,
    checklist: list[dict[str, Any]],
    inputs: TrainInputs | None,
    security_id: str,
    requested_by: str,
    now: datetime,
) -> StageResult:
    from sr.onboarding.checklist import get_item

    c = cfg()
    target = str(c["target_id"])
    items: dict[str, tuple[str, dict[str, Any]]] = {}
    d_item, e_item = get_item(checklist, "dataset"), get_item(checklist, "model_eval")

    # 1 · dataset for the pool (kept when it was already built)
    dset = d_item["detail"] if d_item["status"] in ("done", "waived") else None
    if dset is None or not dset.get("dataset_version_id"):
        if inputs is None or (inputs.provider is None and inputs.rows is None):
            return StageResult(
                {}, {}, [], "no market-data provider for the training pool (D-13 vendor not selected)"
            )
        members = pool(conn, security_id)
        if inputs.rows is not None:
            days = sorted(pd.to_datetime(inputs.rows["session_date"]).dt.date.unique())
            start, end = days[0], days[-1]
        else:
            start, end = window(now)
        parent = conn.execute(
            "select dataset_version_id from training_dataset_versions where target_id = %s::target_id "
            "order by created_at desc limit 1",
            (target,),
        ).fetchone()
        built = ds.build_dataset(
            conn, inputs.provider, members, start, end, target, as_of=now,
            parent_dataset_version_id=parent["dataset_version_id"] if parent else None,
            out_dir=inputs.out_dir, rows=inputs.rows,
        )  # fmt: skip
        kept = built.frame[built.frame["exclusion"].isna()]
        mine = kept[kept["security_id"] == security_id]
        dset = {
            "dataset_version_id": built.dataset_version_id,
            "pool": members,
            "time_range": built.row["time_range"],
            "n_rows": built.row["n_rows"],
            "n_rows_new_security": int(len(mine)),
            "n_holdout_rows_new_security": int((mine["split"] == "holdout").sum()),
            "availability_check_passed": built.row["availability_check_passed"],
        }
        why = []
        if not built.row["availability_check_passed"]:
            why.append("Training dataset availability-time check failed")
        if len(mine) < int(c["min_new_security_rows"]):
            why.append(f"New security has {len(mine)} rows < {c['min_new_security_rows']}")
        if dset["n_holdout_rows_new_security"] < int(c["min_new_security_holdout_rows"]):
            why.append(
                f"New security has {dset['n_holdout_rows_new_security']} holdout rows < {c['min_new_security_holdout_rows']}"
            )
        if why:
            items["dataset"] = ("failed", dset | {"reasons": why})
            return StageResult(items, {"dataset_version_id": built.dataset_version_id}, why)
        items["dataset"] = ("done", dset)
    ds_id = str(dset["dataset_version_id"])

    # 2 · the sector model and the company candidate (training is idempotent on the same inputs)
    ev = dict(e_item["detail"] or {})
    comparator = ev.get("comparator") or live_direction_model(conn)
    if comparator is None:
        why = ["No live direction model to compare against (train and register the market-layer model first)"]
        items["model_eval"] = ("failed", {"reasons": why})
        return StageResult(items, {"dataset_version_id": ds_id}, why)
    models = dict(ev.get("models") or {})
    for key in ("recipe", "company_candidate_recipe"):
        recipe = str(c[key])
        if recipe not in models:
            r = run_training(
                conn, ds_id, seed=None if inputs is None else inputs.seed, now=now,
                out_dir=None if inputs is None else inputs.out_dir, parent_model_version_id=comparator,
                recipe=recipe, event_times=None if inputs is None else inputs.event_times,
            )  # fmt: skip
            if r.status != "completed":
                why = [f"{recipe} training failed: {r.status}"]
                items["model_eval"] = ("failed", {"models": models, "comparator": comparator, "reasons": why})
                return StageResult(items, {"dataset_version_id": ds_id}, why)
            models[recipe] = str(r.artifact_paths["model_version_id"])
    sector, company = models[str(c["recipe"])], models[str(c["company_candidate_recipe"])]

    # 3 · holdout evaluation of the sector model against the live one; the company candidate against the sector model
    if e_item["status"] not in ("done", "waived") or not ev.get("holdout_evaluation_id"):
        times = None if inputs is None else inputs.event_times
        r_sec = evaluate_candidate(conn, sector, comparator, ds_id, now, include_shadow=False,
                                   event_times=times, version=str(c["gate_version"]))  # fmt: skip
        r_co = evaluate_candidate(conn, company, sector, ds_id, now, include_shadow=False,
                                  event_times=times, version=str(c["gate_version"]))  # fmt: skip
        hold = r_co.comparison.by_subset.get("holdout") or {}
        co_up = (hold.get("brier") or {}).get("ci95", [None, None])[1]
        ev = {
            "comparator": comparator,
            "models": models,
            "model_ids": [sector, company],
            "holdout_evaluation_id": r_sec.evaluation_id,
            "gate_result": r_sec.gate.result,
            "failed_conditions": r_sec.gate.failed_conditions,
            "company_score": _group(r_sec.comparison.groups, security_id),
            "company_offset": {
                "holdout_evaluation_id": r_co.evaluation_id,
                "holdout_improved": co_up is not None and co_up < 0,
                "holdout_brier_ci95": (hold.get("brier") or {}).get("ci95"),
            },
        }
        if r_sec.gate.result != "pass":
            why = [
                f"Market + sector model failed the holdout gate: {', '.join(r_sec.gate.failed_conditions)}"
            ]
            items["model_eval"] = ("failed", ev | {"reasons": why})
            return StageResult(items, {"dataset_version_id": ds_id}, why)
        items["model_eval"] = ("done", ev)

    # 4 · both into shadow (the requester starts it; nothing is deployed)
    for mid in (sector, company):
        st = conn.execute("select status from model_versions where model_version_id = %s", (mid,)).fetchone()
        if st is not None and st["status"] == "candidate":
            deploy.enter_shadow(conn, mid, requested_by, note=f"onboarding {security_id}: stage 6 passed")
    return StageResult(
        items,
        {"dataset_version_id": ds_id, "model_version_id": sector, "param_policy": "market_sector_only"},
        [],
    )
