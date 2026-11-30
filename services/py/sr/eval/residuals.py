"""Back-office forecast-vs-actual report (MP §7.1 ②③; D-44; DP 3.15; config/eval_fva.yaml report; AC-55; OQ-74).

Over the last `window_sessions` sessions of settled PRIMARY forecasts (the schedule slots, D-23) of a target:
- groups by slot / security / regime (sigma_hat_pp tercile of the window for direction, the p50 of the move for
  regular_60m_move): counts, hit rate, Brier, BSS vs class_frequency, p80 / p90 coverage, mean width, and a residual
  with a session-block CI —
    direction: confidence - accuracy (forecast probability of the predicted class minus hit): > 0 = overconfident;
    move:      |relative move| - p50 (pp);
- calibration by slot: top-class reliability bins (mean forecast vs observed) and the weighted gap;
- flags: groups with enough rows whose calibration gap exceeds `calibration_gap_flag` or whose residual CI
  excludes 0. Groups below `flag_min_rows` show counts only and are never flagged (MP §7.1 护栏).
One immutable fva_reports row per run; predictions and settlements are only read.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES, brier
from sr.eval.review_queue import window_start
from sr.ids import new_id
from sr.timeguard import assert_not_after, ensure_utc


def cfg() -> dict[str, Any]:
    return dict(load("eval_fva")["report"])


def _r(x: float | None, nd: int = 6) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def rows_for(conn: Conn, target_id: str, as_of: datetime, sessions: int) -> list[dict[str, Any]]:
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = [
        dict(r)
        for r in conn.execute(
            """select p.prediction_id, p.security_id, p.schedule_slot_id, p.probabilities, p.predicted_class,
                      p.sigma_hat_pp, p.interval, p.move_quantiles, r.model_version_id, r.baseline_model_version_id,
                      s.outcome_class, s.hit, s.brier, s.abs_relative_move_pp, s.relative_return_pp, s.settled_at,
                      sn.session_date, f.inside_p80, f.inside_p90
                 from predictions p join prediction_runs r using (run_id)
                 join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
                 join prediction_targets tg on tg.target_row_id = p.target_row_id and tg.target_id = %(target)s::target_id
                 join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                      and s.settled_at <= %(t)s and s.invalid_reason is null
                 left join forecast_vs_actual f on f.prediction_id = p.prediction_id
                where p.is_primary and p.shadow_of_prediction_id is null and sn.session_date >= %(start)s""",
            {"target": target_id, "t": t, "start": window_start(t, sessions)},
        ).fetchall()
    ]
    assert_not_after([r["settled_at"] for r in rows], as_of, "settlements")
    for r in rows:
        if r["inside_p80"] is None and r["move_quantiles"] and r["abs_relative_move_pp"] is not None:
            y = float(r["abs_relative_move_pp"])
            r["inside_p80"] = y <= float(r["move_quantiles"]["p80"])
            r["inside_p90"] = y <= float(r["move_quantiles"]["p90"])
        if r["inside_p80"] is None and r["interval"] and r["relative_return_pp"] is not None:
            q, y = r["interval"]["quantiles"], float(r["relative_return_pp"])
            r["inside_p80"] = float(q["p10"]) <= y <= float(q["p90"])
    return rows


def _class_freq(conn: Conn, ids: set[str]) -> dict[str, dict[str, float]]:
    out = {}
    for r in conn.execute(
        "select model_version_id, hyperparams from model_versions where model_version_id = any(%s) and model_family = 'class_frequency'",
        (sorted(ids),),
    ).fetchall():
        out[r["model_version_id"]] = {c: float(r["hyperparams"]["class_frequency"][c]) for c in CLASSES}
    return out


def _regimes(rows: list[dict[str, Any]], direction: bool) -> list[str | None]:
    def level(r: dict[str, Any]) -> float | None:
        if direction:
            return None if r["sigma_hat_pp"] is None else float(r["sigma_hat_pp"])
        return float(r["move_quantiles"]["p50"]) if r["move_quantiles"] else None

    vals = [level(r) for r in rows]
    known = [v for v in vals if v is not None]
    if len(known) < 3:
        return [None for _ in rows]
    lo, hi = np.quantile(known, [1 / 3, 2 / 3])
    return [
        None if v is None else "low_vol" if v <= lo else "high_vol" if v > hi else "normal_vol" for v in vals
    ]


def reliability_top(rows: list[dict[str, Any]], width: float) -> tuple[list[dict[str, Any]], float | None]:
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for r in rows:
        top = max(float(v) for v in r["probabilities"].values())
        b = min(math.floor(top / width + 1e-9), round(1 / width) - 1)
        bins[b].append((top, r["predicted_class"] == r["outcome_class"]))
    out, gap, n = [], 0.0, 0
    for k, v in sorted(bins.items()):
        mf, ob = float(np.mean([x for x, _ in v])), float(np.mean([h for _, h in v]))
        out.append({"p_low": round(k * width, 6), "p_high": round((k + 1) * width, 6), "n": len(v),
                    "mean_forecast": _r(mf), "observed": _r(ob)})  # fmt: skip
        gap += abs(mf - ob) * len(v)
        n += len(v)
    return out, (gap / n if n else None)


def group_metrics(
    rows: list[dict[str, Any]],
    direction: bool,
    freq: dict[str, dict[str, float]],
    c: dict[str, Any],
    seed: int,
) -> dict[str, Any]:
    n = len(rows)
    out: dict[str, Any] = {"n_settled": n, "n_sessions": len({r["session_date"] for r in rows})}
    keys = ["hit_rate", "brier", "bss_class_frequency", "coverage_p80", "coverage_p90", "mean_width_pp",
            "residual", "residual_ci95", "calibration_gap"]  # fmt: skip
    out |= dict.fromkeys(keys)
    out["residual_kind"] = "confidence_minus_accuracy" if direction else "abs_move_minus_p50_pp"
    if n < int(c["flag_min_rows"]):
        return out | {"enough": False}
    b = load("eval")["bootstrap"]
    for key, col in (("coverage_p80", "inside_p80"), ("coverage_p90", "inside_p90")):
        v = [bool(r[col]) for r in rows if r[col] is not None]
        out[key] = _r(float(np.mean(v))) if v else None
    if direction:
        d = [r for r in rows if r["probabilities"] and r["outcome_class"]]
        hits = np.asarray([r["predicted_class"] == r["outcome_class"] for r in d], dtype=float)
        top = np.asarray([max(float(v) for v in r["probabilities"].values()) for r in d])
        out["hit_rate"] = _r(float(hits.mean()))
        bm = float(np.mean([float(r["brier"]) for r in d]))
        out["brier"] = _r(bm)
        refs = [brier(freq[r["baseline_model_version_id"]], r["outcome_class"]) for r in d
                if r["baseline_model_version_id"] in freq]  # fmt: skip
        if len(refs) == len(d) and np.mean(refs) > 0:
            out["bss_class_frequency"] = _r(1 - bm / float(np.mean(refs)))
        w = [
            float(r["interval"]["quantiles"]["p90"]) - float(r["interval"]["quantiles"]["p10"])
            for r in d
            if r["interval"]
        ]
        out["mean_width_pp"] = _r(float(np.mean(w))) if w else None
        res = top - hits
        _, gap = reliability_top(d, float(load("eval_fva")["calibration_bin_width"]))
        out["calibration_gap"] = _r(gap)
        dd = [r["session_date"] for r in d]
    else:
        d = [r for r in rows if r["move_quantiles"] and r["abs_relative_move_pp"] is not None]
        res = np.asarray([float(r["abs_relative_move_pp"]) - float(r["move_quantiles"]["p50"]) for r in d])
        out["mean_width_pp"] = (
            _r(float(np.mean([float(r["move_quantiles"]["p80"]) for r in d]))) if d else None
        )
        dd = [r["session_date"] for r in d]
    if len(res):
        est, lo, hi = index_bootstrap(len(res), dd, lambda ix: float(res[ix].mean()), seed,
                                      int(b["n_resamples"]), float(b["ci"]))  # fmt: skip
        out["residual"], out["residual_ci95"] = _r(est), [_r(lo), _r(hi)]
    return out | {"enough": True}


def build_report(
    conn: Conn, target_id: str, as_of: datetime, seed: int = 20261130
) -> tuple[str, dict[str, Any]]:
    c = cfg()
    direction = target_id == "regular_60m"
    rows = rows_for(conn, target_id, as_of, int(c["window_sessions"]))
    freq = _class_freq(conn, {r["baseline_model_version_id"] for r in rows if r["baseline_model_version_id"]})
    regimes = _regimes(rows, direction)
    for r, reg in zip(rows, regimes, strict=True):
        r["regime"] = reg
    cols = {"slot": "schedule_slot_id", "security": "security_id", "regime": "regime"}
    groups: dict[str, list[dict[str, Any]]] = {
        "all": [{"key": "all"} | group_metrics(rows, direction, freq, c, seed)]
    }
    flags: list[dict[str, Any]] = []
    for i, dim in enumerate(c["groups"]):
        col = cols[dim]
        out: list[dict[str, Any]] = []
        for j, key in enumerate(sorted({str(r[col]) for r in rows if r[col] is not None})):
            g: dict[str, Any] = {"key": key} | group_metrics([r for r in rows if str(r[col]) == key], direction, freq, c,
                                             seed + 100 * i + j)  # fmt: skip
            gf: list[str] = []
            if g["enough"]:
                if g["calibration_gap"] is not None and g["calibration_gap"] > float(
                    c["calibration_gap_flag"]
                ):
                    gf.append("calibration_gap")
                ci = g["residual_ci95"]
                if (
                    c.get("residual_ci_excludes_zero")
                    and ci
                    and ci[0] is not None
                    and (ci[0] > 0 or ci[1] < 0)
                ):
                    gf.append("residual_bias")
            g["flags"] = gf
            flags += [{"dim": dim, "key": key, "kind": k, "residual": g["residual"], "residual_ci95": g["residual_ci95"],
                       "calibration_gap": g["calibration_gap"], "n": g["n_settled"]} for k in gf]  # fmt: skip
            out.append(g)
        groups[dim] = out
    cal: list[dict[str, Any]] = []
    if direction:
        width = float(load("eval_fva")["calibration_bin_width"])
        for slot in sorted({r["schedule_slot_id"] for r in rows if r["schedule_slot_id"]}):
            d = [
                r for r in rows if r["schedule_slot_id"] == slot and r["probabilities"] and r["outcome_class"]
            ]
            bins, gap = reliability_top(d, width)
            cal.append({"slot": slot, "n": len(d), "bins": bins, "gap": _r(gap),
                        "enough": len(d) >= int(c["flag_min_rows"])})  # fmt: skip
    rid = new_id("fvr")
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    report = {"groups": groups, "calibration_by_slot": cal, "flags": flags,
              "model_version_ids": sorted({r["model_version_id"] for r in rows})}  # fmt: skip
    conn.execute(
        """insert into fva_reports (report_id, target_id, as_of, config_version, window_sessions, model_version_ids,
               groups, calibration_by_slot, flags)
           values (%s, %s::target_id, %s, %s, %s, %s, %s, %s, %s)""",
        (rid, target_id, t, c["version"], int(c["window_sessions"]), report["model_version_ids"], jsonb(groups),
         jsonb(cal), jsonb(flags)),
    )  # fmt: skip
    return rid, report
