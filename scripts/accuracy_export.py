"""Export daily-horizon forecasts and their settlements for the accuracy dashboard (read-only on the database).

Usage: DIRECT_URL=… uv run python scripts/accuracy_export.py OUT.json
One row per published close_1d / close_5d / close_20d forecast (main model and shadows), with its settlement when it
has one. The connection is read-only (default_transaction_read_only); nothing is written to the database. The output is
{rows, meta}; meta carries this script's own text so readers can check how each column is made.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

# Model names are built from each model's own record (calibration, move model, history start, end of its id), so a
# new version gets a name without editing this file. The role (main / shadow) is a separate column: it can change.
MODELS_SQL = """
select m.model_version_id, m.calibration_version, m.hyperparams->>'move_model' as move_model,
       d.time_range->>'start' as data_start
from model_versions m
left join training_runs t on t.training_run_id = m.training_run_id
left join training_dataset_versions d on d.dataset_version_id = t.dataset_version_id
where m.model_version_id = any(%s)
"""

SQL = """
select p.prediction_id, upper(substr(p.security_id, 5)) as ticker,
       replace(replace(p.target_row_id, 'tgt_close_', ''), '_v1', '') as horizon,
       p.is_primary, p.locked->>'model_version_id' as model_version_id,
       (p.published_at at time zone 'America/New_York')::date as published,
       (p.target_end_at at time zone 'America/New_York')::date as ends,
       p.status::text as status, p.predicted_class,
       (p.probabilities->>'outperform')::float as p_out, (p.probabilities->>'flat')::float as p_flat,
       (p.probabilities->>'underperform')::float as p_under, p.threshold_pp::float as flat_band_pp,
       p.interval->>'method' as range_method,
       (p.interval->'quantiles'->>'p10')::float as range_p10, (p.interval->'quantiles'->>'p90')::float as range_p90,
       s.stock_return_pct::float as stock_pct, s.benchmark_return_pct::float as basket_pct,
       s.relative_return_pp::float as rel_pp, s.outcome_class as actual, s.hit, s.brier::float as brier,
       s.invalid_reason::text as invalid_reason
from predictions p
left join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
where p.target_row_id in ('tgt_close_1d_v1', 'tgt_close_5d_v1', 'tgt_close_20d_v1')
  and p.published_at is not null
order by p.published_at, p.security_id, p.target_row_id, p.is_primary desc, p.prediction_id
"""


def label(model_id: str | None, info: dict[str, Any] | None) -> str:
    """e.g. "Platt · 2016+ data · …B3K761", "Platt + move range · 2018+ data · …EEY8T0"; unknown models show their id."""
    if not model_id:
        return "unknown"
    if not info:
        return model_id
    cal = str(info.get("calibration_version") or "")
    name = (
        "Isotonic"
        if cal.startswith("cal_isotonic")
        else "Platt"
        if cal.startswith("cal_platt")
        else "Uncalibrated"
    )
    if info.get("move_model"):
        name += " + move range"
    start = info.get("data_start")
    parts = [name] + ([f"{str(start)[:4]}+ data"] if start else []) + [f"…{model_id[-6:]}"]
    return " · ".join(parts)


def row(r: dict[str, Any], models: dict[str, dict[str, Any]]) -> dict[str, Any]:
    settled = r["actual"] is not None and r["invalid_reason"] is None
    inside = None
    if settled and r["range_p10"] is not None and r["rel_pp"] is not None:
        inside = int(r["range_p10"] <= r["rel_pp"] <= r["range_p90"])
    probs = [r["p_out"], r["p_flat"], r["p_under"]]
    return {
        "prediction_id": r["prediction_id"],
        "published": r["published"].isoformat(),
        "ends": r["ends"].isoformat() if r["ends"] else None,
        "ticker": r["ticker"],
        "horizon": r["horizon"],
        "role": "main" if r["is_primary"] else "shadow",
        "model": label(r["model_version_id"], models.get(r["model_version_id"] or "")),
        "model_version_id": r["model_version_id"],
        "state": "settled" if settled else ("invalid" if r["invalid_reason"] else r["status"]),
        "predicted": r["predicted_class"],
        "confidence": max(p for p in probs if p is not None) if any(p is not None for p in probs) else None,
        "p_outperform": r["p_out"],
        "p_flat": r["p_flat"],
        "p_underperform": r["p_under"],
        "flat_band_pp": r["flat_band_pp"],
        "range_method": r["range_method"],
        "range_p10_pp": r["range_p10"],
        "range_p90_pp": r["range_p90"],
        "stock_pct": r["stock_pct"],
        "basket_pct": r["basket_pct"],
        "rel_pp": r["rel_pp"],
        "actual": r["actual"] if settled else None,
        "hit": (int(r["hit"]) if r["hit"] is not None else None) if settled else None,
        "brier": r["brier"] if settled else None,
        "inside_range": inside,
    }


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("accuracy.json")
    url = os.environ.get("DIRECT_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("set DIRECT_URL (read-only use)")
    with psycopg.connect(
        url, options="-c default_transaction_read_only=on", row_factory=psycopg.rows.dict_row
    ) as c:
        raw = c.execute(SQL).fetchall()
        ids = sorted({r["model_version_id"] for r in raw if r["model_version_id"]})
        models = {m["model_version_id"]: m for m in c.execute(MODELS_SQL, (ids,)).fetchall()}
        rows = [row(r, models) for r in raw]
    meta = [
        {"label": "Exported", "value": datetime.now(UTC).isoformat(timespec="seconds")},
        {
            "label": "Input",
            "value": "predictions + prediction_settlements (reporting version), production, read-only",
        },
        {"label": Path(__file__).name, "value": Path(__file__).read_text(), "type": "code", "lang": "python"},
    ]
    out.write_text(json.dumps({"rows": rows, "meta": meta}, indent=None, separators=(",", ":")))
    print(f"{len(rows)} rows, {sum(r['state'] == 'settled' for r in rows)} settled -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
