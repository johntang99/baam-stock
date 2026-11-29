"""Live shadow forecasts (DP 3.05; MP §2.2 影子测试; D-21; AC-20; OQ-72).

Every model in status `shadow` forecasts next to the live model at the same point: same snapshot, same inputs, same
publish time (so the same t0 rule picks the same start quote) and the same sampling fields as the live forecast it
shadows. A shadow forecast is never primary, always `internal_shadow` (viewers never see it) and names its live
pair in `shadow_of_prediction_id`. It is settled like any forecast, and is scored only after settlement
(sr.eval.evaluation.shadow_rows / view shadow_scored), so nothing about it reaches a score before its window ends.
A shadow failure never affects the live forecasts.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from sr.db import Conn
from sr.forecast.publish import publish
from sr.forecast.run import LoadedModels, forecast_snapshot, load_models

log = logging.getLogger(__name__)

TARGET_OF_ROW = {"tgt_regular_60m_v1": "regular_60m", "tgt_regular_60m_move_v1": "regular_60m_move"}
SAMPLING_FIELDS = ("sampling_rule", "schedule_slot_id", "schedule_version", "scheduled_for")


def shadow_models(conn: Conn, target_id: str) -> list[str]:
    return [
        r["model_version_id"]
        for r in conn.execute(
            "select model_version_id from model_versions where status = 'shadow' and target_id = %s::target_id "
            "and model_family not in ('class_frequency', 'har_vol') order by model_version_id",
            (target_id,),
        ).fetchall()
    ]


def _with_candidate(conn: Conn, live: LoadedModels, target_id: str, model_version_id: str) -> LoadedModels:
    if target_id == "regular_60m":
        m = load_models(conn, model_version_id, live.move_id)
        return replace(live, direction=m.direction, direction_id=m.direction_id, direction_status=m.direction_status,
                       calibration_version=m.calibration_version, baseline_id=m.baseline_id,
                       class_frequency=m.class_frequency)  # fmt: skip
    m = load_models(conn, live.direction_id, model_version_id)
    return replace(
        live, move=m.move, move_id=m.move_id, move_status=m.move_status, har=m.har, har_id=m.har_id
    )


def run_shadow(
    conn: Conn,
    live_prediction_ids: list[str],
    provider: Any,
    live: LoadedModels,
    history: pd.DataFrame,
    feature_dir: Path | None = None,
) -> list[str]:
    """Shadow forecasts for the given live forecasts (published, primary or slot ones). Returns the new ids."""
    if not live_prediction_ids:
        return []
    rows = conn.execute(
        """select p.*, r.snapshot_id, r.trigger_type as run_trigger from predictions p join prediction_runs r using (run_id)
            where p.prediction_id = any(%s) and p.shadow_of_prediction_id is null and p.published_at is not null""",
        (live_prediction_ids,),
    ).fetchall()
    made: list[str] = []
    for lp in rows:
        target_id = TARGET_OF_ROW.get(lp["target_row_id"])
        if target_id is None:
            continue
        for mid in shadow_models(conn, target_id):
            if mid in (live.direction_id, live.move_id):
                continue
            try:
                models = _with_candidate(conn, live, target_id, mid)
                res = forecast_snapshot(
                    conn, lp["snapshot_id"], provider, models, history, lp["published_at"], feature_dir=feature_dir,
                    publish_now=False, targets=[target_id], trigger_type=lp["run_trigger"],
                    trigger_at=lp["scheduled_for"] or lp["published_at"],
                )  # fmt: skip
                runs, preds = res.runs, res.predictions
                for r in runs:
                    r["idempotency_key"] = f"shadow|{mid}|of:{lp['prediction_id']}"
                for p in preds:
                    p |= {k: lp[k] for k in SAMPLING_FIELDS}
                    p |= {"is_primary": False, "display_tier": "internal_shadow", "supersedes_prediction_id": None,
                          "shadow_of_prediction_id": lp["prediction_id"], "event_id": lp["event_id"]}  # fmt: skip
                pub = publish(conn, runs, preds)
                made += [] if pub.reused else pub.prediction_ids
            except Exception:  # a shadow must never break the live line
                log.exception("shadow forecast failed for %s (model %s)", lp["prediction_id"], mid)
    return made


def shadow_sessions(conn: Conn, model_version_id: str) -> int:
    """Settled shadow sessions (the same count the submit function checks)."""
    r = conn.execute("select shadow_session_count(%s) as n", (model_version_id,)).fetchone()
    assert r is not None
    return int(r["n"])


def pending_scores_hidden(conn: Conn, model_version_id: str, as_of: datetime) -> int:
    """Shadow forecasts made but not scoreable yet at as_of (window not ended or not settled) — shown as a count."""
    r = conn.execute(
        """select count(*) as n from predictions p join prediction_runs r using (run_id)
            where r.model_version_id = %s and p.shadow_of_prediction_id is not null
              and (p.target_end_at is null or p.target_end_at > %s or p.status <> 'settled')""",
        (model_version_id, as_of),
    ).fetchone()
    assert r is not None
    return int(r["n"])
