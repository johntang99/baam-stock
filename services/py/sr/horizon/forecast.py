"""Mid-horizon forecasts at the 16:30 slot of sched-0.2 (DP 5.08; AC-62, AC-67; OQ-75).

publish_session(): for one security and session D, a post-close daily snapshot (trigger `scheduled`, market closed,
the day's return from daily bars) and one forecast per horizon target from the primary model, plus one shadow
forecast per model in shadow for that target (same point, `shadow_of_prediction_id`, never primary, always
internal_shadow). Inputs are what was available at D 16:30 ET (bars, fundamentals, events). No sigma or no bars ->
abstained/insufficient_data. A target with no model at all gets no row (there is no model to lock). Forecasts are `internal_shadow` unless their model is live and the security covered;
viewers see them only through the visibility levels (D-33; horizon targets need v3 and a passing slice).
The worker only schedules this when `horizon.enabled` is true (default false); nothing turns it on automatically.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

import sr
from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.metrics import CLASSES
from sr.forecast.publish import publish
from sr.forecast.run import security_is_public, tier
from sr.horizon import labels as lb
from sr.horizon.bars import load_bars, with_index
from sr.horizon.features import bar_features, expected_earnings_features, publish_at, row_features
from sr.horizon.fundamentals import load_pit
from sr.horizon.train import load_model
from sr.ids import new_id


def cfg() -> dict[str, Any]:
    return dict(load("horizon"))


def slot() -> dict[str, Any]:
    return dict(cfg()["schedule"]["extra_slots"][0])


def primary_model(conn: Conn, target_id: str) -> str | None:
    """The active deployment's model, else the newest non-rejected horizon model of the target (internal).
    fr-0.1 models (flat from the move model, OQ-114) are shadow only and never chosen here."""
    r = conn.execute(
        "select to_model_version_id from model_deployments where target_id = %s::target_id and state = 'active'",
        (target_id,),
    ).fetchone()
    if r is not None:
        return str(r["to_model_version_id"])
    r = conn.execute(
        """select model_version_id from model_versions where target_id = %s::target_id and model_family <> 'class_frequency'
              and status not in ('rejected', 'rolled_back', 'retired', 'shadow') and not (hyperparams ? 'flat_model')
              order by model_version_id desc limit 1""",
        (target_id,),
    ).fetchone()
    return None if r is None else str(r["model_version_id"])


def shadow_models(conn: Conn, target_id: str) -> list[str]:
    return [r["model_version_id"] for r in conn.execute(
        """select model_version_id from model_versions where target_id = %s::target_id and status = 'shadow'
              and model_family <> 'class_frequency' order by 1""", (target_id,)).fetchall()]  # fmt: skip


def snapshot(conn: Conn, security_id: str, d: date, pub: datetime, bars: pd.DataFrame, bv: str) -> str:
    key = f"hz|{security_id}|{d.isoformat()}"
    have = conn.execute(
        "select snapshot_id from security_state_snapshots where dedupe_key = %s", (key,)
    ).fetchone()
    if have is not None:
        return str(have["snapshot_id"])
    own = bars[(bars["security_id"] == security_id) & (bars["session_date"] == d)]
    ok = not own.empty
    wm = pd.to_datetime(bars["available_at"], utc=True).max().to_pydatetime() if len(bars) else pub
    sid = new_id("snap")
    conn.execute(
        """insert into security_state_snapshots (snapshot_id, security_id, trigger_type, trigger_ref, analysis_as_of,
               evidence_watermark, market_watermark, market_state, session_date, benchmark_version_id, day_return_pct,
               new_catalyst_found, explanation_status, explanation_summary, data_quality, run_state, quality_issues,
               last_valid_at, valid_until, prediction_readiness, dedupe_key, published_at)
           values (%s, %s, 'scheduled', %s, %s, %s, %s, 'closed', %s, %s, %s, false, 'insufficient', %s,
                   %s::data_quality, 'complete', %s, %s, %s, %s, %s, %s)""",
        (sid, security_id, f"horizon:{slot()['slot_id']}", pub, pub, min(wm, pub), d, bv,
         float(own["day_ret"].iloc[0] * 100) if ok and not pd.isna(own["day_ret"].iloc[0]) else None,
         "Post-close mid-horizon forecast snapshot (daily bars; no intraday explanation)", "ok" if ok else "partial",
         jsonb([] if ok else [{"issue": "missing_daily_bar"}]), pub if ok else None, pub + timedelta(days=1),
         jsonb({"horizon": {"status": "ready" if ok else "insufficient_data"}}), key, pub),
    )  # fmt: skip
    return sid


def _one(conn: Conn, mid: str, target: str, tcfg: dict[str, Any], security_id: str, d: date, pub: datetime,
         win: lb.Window, sig: lb.SigmaH, x: pd.DataFrame | None, bv: str, snap: str, aslice: str, public: bool,
         is_shadow: bool) -> tuple[dict[str, Any], dict[str, Any]]:  # fmt: skip
    from sr.train.train import design

    c = cfg()
    s = slot()
    mv = conn.execute("select * from model_versions where model_version_id = %s", (mid,)).fetchone()
    assert mv is not None
    base = conn.execute("select model_version_id from model_versions where training_run_id = %s and model_family = 'class_frequency'",
                        (mv["training_run_id"],)).fetchone()  # fmt: skip
    thr = None if sig.sigma_hat_pp is None else float(c["threshold"]["k"]) * sig.sigma_hat_pp
    run_id = new_id("run")
    p: dict[str, Any] = {
        "prediction_id": new_id("pred"), "run_id": run_id, "target_row_id": tcfg["target_row_id"], "security_id": security_id,
        "event_id": None, "display_tier": "internal_shadow" if is_shadow else tier(mv["status"], public),
        "is_primary": not is_shadow, "sampling_rule": "schedule_slot", "schedule_slot_id": s["slot_id"],
        "schedule_version": c["schedule"]["schedule_version"], "scheduled_for": pub, "supersedes_prediction_id": None,
        "valid_until": win.start_at, "published_at": pub, "target_end_at": win.end_at, "probabilities": None,
        "predicted_class": None, "interval": None, "sigma_hat_pp": sig.sigma_hat_pp, "threshold_pp": thr,
        "move_quantiles": None, "edge_vs_baseline": None, "abstain_reason": None, "status": "published",
        "audience_slice": aslice, "shadow_of_prediction_id": None,
        "locked": {"target_definition_version": c["target_definition_version"],
                   "quote_rule_version": load("quote_rules")["quote_rule_version"], "benchmark_version_id": bv,
                   "calendar_version": get_calendar().session(d).calendar_version, "model_version_id": mid,
                   "calibration_version": mv["calibration_version"], "schema_version": sr.SCHEMA_VERSION,
                   "sigma_model_version": sig.sigma_model_version, "sigma_hat_pp": sig.sigma_hat_pp,
                   "threshold_k": float(c["threshold"]["k"]), "threshold_pp": thr,
                   "feature_set_version": c["features"]["feature_set_version"]},
    }  # fmt: skip
    if x is None or sig.sigma_hat_pp is None:
        p |= {"status": "abstained", "abstain_reason": "insufficient_data"}
    else:
        model, art = load_model(conn, mid)
        lacking = [n for n in model.features if f"f_{n}" not in x.columns]
        if lacking:  # an hz-0.2 model without the filing calendar: fail, never impute "no earnings" (OQ-87)
            raise FileNotFoundError(
                f"inputs {lacking} need the SEC filing calendar (sr filings sync) or VIX bars"
            )
        stale = [n for n in model.features if n.startswith("vix_") and pd.isna(x[f"f_{n}"]).any()]
        if stale:  # an hz-0.3 model with a missing or stale VIX: fail (the job retries), never impute (OQ-89)
            raise RuntimeError(f"VIX inputs {stale} missing or stale for {security_id} {d} (sr horizon vix)")
        probs: np.ndarray | None = np.asarray(model.proba(design(x, model.features)))[0]
        mult = art.get("interval_multipliers")
        mm = art.get("move_model")
        fm = art.get("flat_model")
        if fm:  # fr-0.1 shadow models (OQ-114): P(flat) from the move model, out / under keep the ratio
            from sr.horizon import move

            if not is_shadow:
                raise RuntimeError(f"{mid}: fr-0.1 (flat from the move model) runs as a shadow only")
            sc = np.asarray([np.nan])
            if mm and all(col in x.columns for col in move.NEEDS):
                sc = move.scale(mm, x, np.asarray([sig.sigma_hat_pp]))
            pf = move.flat_probability(fm, np.asarray([thr]), sc)
            if not np.isfinite(pf[0]):  # a missing move input: abstain, never use the model's own flat
                p |= {"status": "abstained", "abstain_reason": "insufficient_data"}
                probs = None
            else:
                floor = float(load("train")["calibration"].get("prob_floor", 0.0))
                probs = move.with_flat(np.asarray(probs)[None, :], pf, floor)[0]
        if probs is not None:
            pr = {cl: round(float(v), 6) for cl, v in zip(CLASSES, probs, strict=True)}
            top = max(pr, key=lambda q: pr[q])
            pr[top] = round(pr[top] + 1.0 - sum(pr.values()), 6)
            p |= {"probabilities": pr, "predicted_class": top}
        if mm:  # mv-0.1 shadow models (OQ-100): interval from the move model, sigma-h interval kept as the reference
            from sr.horizon import move

            have = all(col in x.columns for col in move.NEEDS)
            q = move.quantiles(mm, x, np.asarray([sig.sigma_hat_pp]))[0] if have else None
            ref = None if not mult else {"method": "sigma_h_multipliers",
                                         "quantiles": {k: round(float(v) * sig.sigma_hat_pp, 6) for k, v in mult.items()}}  # fmt: skip
            p["interval"] = None if q is None else {"quantiles": q, "unit": "relative_pp", "validated": False,
                                                    "method": mm["version"], "reference": ref}  # fmt: skip
            p["locked"]["move_model_version"] = mm["version"]
        elif tcfg["interval"] and mult:
            p["interval"] = {"unit": "relative_pp", "method": "sigma_h_multipliers",
                             "quantiles": {q: round(float(v) * sig.sigma_hat_pp, 6) for q, v in mult.items()}}  # fmt: skip
    run = {
        "run_id": run_id, "trigger_type": "scheduled", "trigger_ref": f"horizon:{s['slot_id']}", "snapshot_id": snap,
        "event_analysis_ids": [], "feature_snapshot_id": f"hz:{security_id}:{d.isoformat()}", "model_version_id": mid,
        "calibration_version": mv["calibration_version"], "baseline_model_version_id": base["model_version_id"] if base else mid,
        "evidence_gaps": [], "publish_deadline": pub + timedelta(minutes=5), "published_at": pub,
        "idempotency_key": f"hz|{security_id}|{d.isoformat()}|{target}|{mid}",
    }  # fmt: skip
    return run, p


@dataclass(frozen=True)
class HorizonPublished:
    snapshot_id: str
    prediction_ids: list[str]
    shadow_prediction_ids: list[str]


def _calendar_times(security_id: str, pub: datetime) -> pd.DataFrame | None:
    """The filing calendar for the security and its peers as known at pub, or None when it was never synced."""
    from sr.evidence.filings import calendar_path, event_times_from_calendar
    from sr.features.event_feats import peers_of

    p = calendar_path()
    if not p.exists():
        return None
    t = event_times_from_calendar(pd.read_parquet(p), [security_id, *peers_of(security_id)])
    return t[t["known_at"] <= pd.Timestamp(pub)]


def publish_session(
    conn: Conn,
    security_id: str,
    d: date,
    targets: list[str] | None = None,
    lookback_days: int = 500,
) -> HorizonPublished:
    from sr.eval.slices import slice_for
    from sr.features.event_feats import event_times
    from sr.snapshot.builder import benchmark_version

    c = cfg()
    pub = publish_at(d)
    bv, w = benchmark_version(conn, security_id, d)
    universe = sorted({security_id, *w})
    bars = with_index(load_bars(conn, universe, d - timedelta(days=lookback_days), d, pub))
    snap = snapshot(conn, security_id, d, pub, bars, bv)
    facts = load_pit(conn, [security_id], pub)
    ev = event_times(conn, [security_id], pub)
    idx = (
        bars.pivot(index="session_date", columns="security_id", values="tr_index").sort_index()
        if len(bars)
        else pd.DataFrame()
    )
    dr = (
        bars.pivot(index="session_date", columns="security_id", values="day_ret").sort_index()
        if len(bars)
        else pd.DataFrame()
    )
    ready = len(idx) and d in idx.index and security_id in idx.columns and all(x in idx.columns for x in w)
    x = None
    times: pd.DataFrame | None = None
    if ready:
        vix = load_bars(conn, ["sec_vix"], d - timedelta(days=60), d, pub)
        times = _calendar_times(security_id, pub)
        f = bar_features(idx, dr, security_id, w, times, vix if len(vix) else None)
        rec: dict[str, Any] = {str(k): v for k, v in f.loc[d].to_dict().items()}
        x = pd.DataFrame([rec | row_features(security_id, pub, facts, ev)])
    public = security_is_public(conn, security_id)
    aslice = slice_for(security_id, pub, ev)
    all_pred: list[str] = []
    shadow_ids: list[str] = []
    for target in targets or [t["target_id"] for t in c["targets"]]:
        k = lb.sessions_of(target)
        tcfg = next(t for t in c["targets"] if t["target_id"] == target)
        win = lb.window_for(pub, k)
        sig = lb.SigmaH(None, 0, c["sigma"]["sigma_model_version"])
        if ready:
            hist = lb.realised(idx, security_id, w, k)
            hist = hist[pd.to_datetime(hist["end_at"], utc=True) <= pub]
            sig = lb.sigma_h(hist[["end_at", "relative_pp"]], pub, k)
        xk = x
        if x is not None and times is not None:  # the expected earnings window depends on the horizon (OQ-99)
            e = expected_earnings_features(pd.Index([d]), security_id, times, k)
            xk = x.assign(**{col: float(e.iloc[0][col]) for col in e.columns})
        prim = primary_model(conn, target)
        live_pid: str | None = None
        for mid in ([prim] if prim else []) + [m for m in shadow_models(conn, target) if m != prim]:
            is_shadow = mid != prim
            run, pred = _one(
                conn,
                mid,
                target,
                tcfg,
                security_id,
                d,
                pub,
                win,
                sig,
                xk,
                bv,
                snap,
                aslice,
                public,
                is_shadow,
            )
            if is_shadow:
                pred["shadow_of_prediction_id"] = (
                    live_pid  # None when no primary forecast exists: internal only
                )
            ids = publish(conn, [run], [pred]).prediction_ids
            if is_shadow:
                shadow_ids += ids
            else:
                live_pid = ids[0]
                all_pred += ids
    return HorizonPublished(snap, all_pred, shadow_ids)
