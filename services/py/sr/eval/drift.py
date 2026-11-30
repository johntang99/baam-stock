"""Drift checks (MP §7.1 ④; D-37; DP 3.12; config/eval_fva.yaml drift; AC-55; OQ-74).

For the model that published the target's primary forecasts (the active deployment, else the newest model used),
compare its settled primary forecasts of the last `recent_sessions` sessions with the `reference_sessions` before
them (the same model; with too few reference rows, its holdout Brier from training):
- regular_60m: mean Brier, recent - reference; a session-block bootstrap of the difference (each window resampled
  by whole sessions) -> drift when the CI lower bound > 0 (worse, and the CI excludes 0);
- regular_60m_move: p80 coverage of the recent window; drift when its CI lies entirely outside nominal ± tolerance.
`by_group` repeats the comparison per schedule slot and per security, so a single bad slot stands out.
Drift opens a `drift` alert (resolved by a later ok check) and, when configured, starts a recalibration candidate in
shadow (sr.train.recalibrate) — never a live change. Every check is one immutable drift_checks row.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn, jsonb
from sr.ids import new_id
from sr.ops.alerts import open_alert, resolve_alerts
from sr.ops.notify import Notifier
from sr.timeguard import assert_not_after, ensure_utc


@dataclass(frozen=True)
class DriftResult:
    drift_check_id: str | None
    target_id: str
    model_version_id: str | None
    result: str  # ok | drift | insufficient | no_model
    diff: float | None
    ci95: list[float] | None
    by_group: list[dict[str, Any]]
    alert_id: str | None
    recalibration_model_version_id: str | None


def cfg() -> dict[str, Any]:
    return dict(load("eval_fva")["drift"])


def _boot() -> tuple[int, float]:
    b = load("eval")["bootstrap"]
    return int(b["n_resamples"]), float(b["ci"])


def live_model(conn: Conn, target_id: str, as_of: datetime) -> str | None:
    r = conn.execute(
        "select to_model_version_id from model_deployments where target_id = %s::target_id and state = 'active'",
        (target_id,),
    ).fetchone()
    if r is not None:
        return str(r["to_model_version_id"])
    r = conn.execute(
        """select r.model_version_id from predictions p join prediction_runs r using (run_id)
             join prediction_targets tg on tg.target_row_id = p.target_row_id and tg.target_id = %s::target_id
            where p.is_primary and p.shadow_of_prediction_id is null and p.published_at <= %s
            order by p.published_at desc limit 1""",
        (target_id, ensure_utc(as_of, "as_of").to_pydatetime()),
    ).fetchone()
    return None if r is None else str(r["model_version_id"])


def scored_rows(conn: Conn, model_version_id: str, target_id: str, as_of: datetime) -> list[dict[str, Any]]:
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = [
        dict(r)
        for r in conn.execute(
            """select p.prediction_id, p.security_id, p.schedule_slot_id, p.move_quantiles, s.brier,
                      s.abs_relative_move_pp, s.settled_at, sn.session_date
                 from predictions p join prediction_runs r using (run_id)
                 join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
                 join prediction_targets tg on tg.target_row_id = p.target_row_id and tg.target_id = %(target)s::target_id
                 join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                      and s.settled_at <= %(t)s and s.invalid_reason is null
                where r.model_version_id = %(m)s and p.is_primary and p.shadow_of_prediction_id is null""",
            {"m": model_version_id, "target": target_id, "t": t},
        ).fetchall()
    ]
    assert_not_after([r["settled_at"] for r in rows], as_of, "settlements")
    for r in rows:
        if target_id == "regular_60m":
            r["value"] = None if r["brier"] is None else float(r["brier"])
        else:
            y, q = r["abs_relative_move_pp"], r["move_quantiles"]
            r["value"] = None if y is None or not q else float(float(y) <= float(q["p80"]))
    return [r for r in rows if r["value"] is not None]


def _windows(rows: list[dict[str, Any]], as_of: datetime, c: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    cal = get_calendar()
    end = cal.session_for_instant(ensure_utc(as_of, "as_of").to_pydatetime()).session_date
    days = sorted({r["session_date"] for r in rows if r["session_date"] <= end})
    recent = days[-int(c["recent_sessions"]) :]
    ref = (
        days[: -int(c["recent_sessions"])][-int(c["reference_sessions"]) :] if len(days) > len(recent) else []
    )
    return recent, ref


def _block_diff(
    a: dict[Any, np.ndarray], b: dict[Any, np.ndarray] | None, const: float | None, seed: int
) -> tuple[float, float, float]:
    """mean(a) - mean(b) (or - const), resampling whole sessions within each side."""
    n, lvl = _boot()
    ka = list(a)
    kb = list(b) if b else []
    rng = np.random.default_rng(seed)

    def stat(sa: list[Any], sb: list[Any]) -> float:
        va = np.concatenate([a[k] for k in sa])
        vb = np.concatenate([b[k] for k in sb]) if b else None
        return float(va.mean() - (vb.mean() if vb is not None else float(const or 0.0)))

    est = stat(ka, kb)
    samples = np.empty(n)
    for i in range(n):
        sa = [ka[j] for j in rng.integers(0, len(ka), len(ka))]
        sb = [kb[j] for j in rng.integers(0, len(kb), len(kb))] if kb else []
        samples[i] = stat(sa, sb)
    q = (1 - lvl) / 2
    return est, float(np.quantile(samples, q)), float(np.quantile(samples, 1 - q))


def _by_day(rows: list[dict[str, Any]], days: list[Any]) -> dict[Any, np.ndarray]:
    ds = set(days)
    out: dict[Any, list[float]] = {}
    for r in rows:
        if r["session_date"] in ds:
            out.setdefault(r["session_date"], []).append(float(r["value"]))
    return {k: np.asarray(v) for k, v in sorted(out.items())}


def _holdout_brier(conn: Conn, model_version_id: str) -> float | None:
    r = conn.execute(
        """select m.value from training_run_metrics m join model_versions v on v.training_run_id = m.training_run_id
            where v.model_version_id = %s and m.subset = 'holdout' and m.group_key = 'all' and m.metric = 'brier'
              and m.reference_model is null order by m.seq limit 1""",
        (model_version_id,),
    ).fetchone()
    return None if r is None else float(r["value"])


def compare(
    rows: list[dict[str, Any]], recent: list[Any], ref: list[Any], target_id: str, c: dict[str, Any],
    holdout: float | None, seed: int,
) -> dict[str, Any]:  # fmt: skip
    a = _by_day(rows, recent)
    na = sum(len(v) for v in a.values())
    out: dict[str, Any] = {
        "recent": {"from": str(recent[0]) if recent else None, "to": str(recent[-1]) if recent else None,
                   "n_sessions": len(a), "n": na, "value": float(np.concatenate(list(a.values())).mean()) if na else None},
    }  # fmt: skip
    if na < int(c["min_rows"]):
        return out | {"reference": {"source": "none"}, "diff": None, "ci95": None, "result": "insufficient"}
    if target_id == "regular_60m":
        b = _by_day(rows, ref)
        nb = sum(len(v) for v in b.values())
        if nb >= int(c["min_rows"]):
            est, lo, hi = _block_diff(a, b, None, seed)
            reference = {"source": "live", "from": str(ref[0]), "to": str(ref[-1]), "n_sessions": len(b), "n": nb,
                         "value": float(np.concatenate(list(b.values())).mean())}  # fmt: skip
        elif holdout is not None:
            est, lo, hi = _block_diff(a, None, holdout, seed)
            reference = {"source": "holdout", "value": holdout}
        else:
            return out | {
                "reference": {"source": "none"},
                "diff": None,
                "ci95": None,
                "result": "insufficient",
            }
        result = "drift" if lo > 0 else "ok"
    else:
        nominal, tol = 0.80, float(c["move_coverage_tolerance_pp"]) / 100
        est, lo, hi = _block_diff(a, None, nominal, seed)
        reference = {"source": "nominal", "value": nominal, "tolerance": tol}
        result = "drift" if lo > tol or hi < -tol else "ok"
    return out | {
        "reference": reference,
        "diff": round(est, 9),
        "ci95": [round(lo, 9), round(hi, 9)],
        "result": result,
    }


def check_drift(
    conn: Conn,
    target_id: str,
    as_of: datetime,
    notifier: Notifier | None = None,
    out_dir: Path | None = None,
    seed: int = 20261130,
) -> DriftResult:
    c = cfg()
    model = live_model(conn, target_id, as_of)
    if model is None:
        return DriftResult(None, target_id, None, "no_model", None, None, [], None, None)
    rows = scored_rows(conn, model, target_id, as_of)
    recent, ref = _windows(rows, as_of, c)
    holdout = _holdout_brier(conn, model) if target_id == "regular_60m" else None
    overall = compare(rows, recent, ref, target_id, c, holdout, seed)
    by_group = []
    for dim, col in (("slot", "schedule_slot_id"), ("security", "security_id")):
        for i, key in enumerate(sorted({str(r[col]) for r in rows if r[col]})):
            g = compare(
                [r for r in rows if str(r[col]) == key], recent, ref, target_id, c, holdout, seed + 7 + i
            )
            by_group.append({"dim": dim, "key": key} | g | {"flagged": g["result"] == "drift"})
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    ref_key = f"{target_id}|{model}"
    alert_id = recal_id = None
    if overall["result"] == "drift":
        worst = [g["key"] for g in by_group if g["flagged"]]
        msg = (f"{target_id} drift: recent {overall['recent']['n_sessions']} sessions {c['metric'] if target_id == 'regular_60m' else 'coverage_p80'} "
               f"{overall['diff']:+.4f} vs {overall['reference']['source']} (95% CI {overall['ci95'][0]:+.4f}..{overall['ci95'][1]:+.4f})"
               + (f"; groups: {', '.join(worst)}" if worst else ""))  # fmt: skip
        alert_id, _ = open_alert(conn, "drift", ref_key, str(c["alert_severity"]), msg, t, notifier)
        if c.get("recalibrate_on_drift") and target_id == "regular_60m":
            recal_id = _recalibrate_once(conn, model, as_of, out_dir)
    elif overall["result"] == "ok":
        resolve_alerts(conn, "drift", ref_key, t)
    did = new_id("dft")
    conn.execute(
        """insert into drift_checks (drift_check_id, target_id, model_version_id, as_of, config_version, metric, recent,
               reference, diff, ci95, result, by_group, alert_id, recalibration_model_version_id)
           values (%s, %s::target_id, %s, %s, %s, %s, %s, %s, %s, %s, %s::drift_result, %s, %s, %s)""",
        (did, target_id, model, t, c["version"], "brier" if target_id == "regular_60m" else "coverage_p80",
         jsonb(overall["recent"]), jsonb(overall["reference"]), overall["diff"], jsonb(overall["ci95"]),
         overall["result"], jsonb(by_group), alert_id, recal_id),
    )  # fmt: skip
    return DriftResult(did, target_id, model, overall["result"], overall["diff"], overall["ci95"], by_group,
                       alert_id, recal_id)  # fmt: skip


def _recalibrate_once(conn: Conn, model: str, as_of: datetime, out_dir: Path | None) -> str | None:
    """One recalibration candidate in shadow per base model at a time."""
    r = conn.execute(
        """select model_version_id from model_versions where status in ('candidate', 'shadow', 'pending_approval')
              and hyperparams -> 'recalibration' ->> 'base_model_version_id' = %s limit 1""",
        (model,),
    ).fetchone()
    if r is not None:
        return str(r["model_version_id"])
    from sr.train.recalibrate import recalibrate

    res = recalibrate(conn, model, as_of, out_dir, trigger="drift")
    return res.model_version_id
