"""Stages 7-8 · shadow and approval (DP 3.08; MP §3 A rows 7-8; D-21, D-36; AC-33; OQ-73).

Stage 7: the stage-6 models run in shadow next to the live model (sr.forecast.shadow). While its onboarding is open the
new security's own live-line forecasts are internal (sr.forecast.run.security_is_public), so nothing about it is
public before approval. The shadow sessions are counted for the NEW security alone (`security_shadow_sessions`; the
database's submit function counts the same, migration 0014). Once the gate's minimum is reached:
- the sector model is evaluated against the live model (dataset holdout + shadow, full gate);
- the company candidate against the sector model on the same live forecasts, and against the live model; the
  company offset is enabled only when both pass (holdout AND shadow improved, D-36), otherwise the sector model is
  submitted, `param_policy` stays `market_sector_only`, and the failed company candidate is rejected;
- the chosen model is submitted for approval in the requester's name (a reviewer who is not the requester approves).
Stage 8: once the chosen model is live through an approved deployment, the request becomes `active` and the
security's coverage tier becomes its target tier, which puts it on the market monitor page.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sr.config import load
from sr.db import Conn
from sr.eval.evaluation import evaluate_candidate
from sr.eval.gate import gate_config
from sr.onboarding.train_stage import StageResult, cfg, live_direction_model
from sr.train import deploy


def security_shadow_sessions(conn: Conn, model_version_id: str, security_id: str) -> int:
    r = conn.execute(
        "select shadow_session_count_for(%s, %s) as n", (model_version_id, security_id)
    ).fetchone()
    assert r is not None
    return int(r["n"])


def onboarding_shadow_securities(conn: Conn) -> list[str]:
    """Securities whose onboarding is in shadow: the live line must forecast them (internally) so the candidates
    have something to shadow (`sr schedule --enqueue` adds them)."""
    rows = conn.execute(
        """select distinct i.security_id from onboarding_requests o
             join security_identifiers i on i.id_type = 'ticker' and i.value = o.ticker and i.valid_to is null
            where o.stage = 'shadow' order by 1"""
    ).fetchall()
    return [str(r["security_id"]) for r in rows]


def _status(conn: Conn, mid: str) -> str | None:
    r = conn.execute("select status from model_versions where model_version_id = %s", (mid,)).fetchone()
    return None if r is None else str(r["status"])


def _passed(ev: Any) -> bool:
    return bool(ev.gate.result == "pass")


def run(
    conn: Conn,
    onboarding_id: str,
    checklist: list[dict[str, Any]],
    security_id: str,
    requested_by: str,
    dataset_version_id: str | None,
    now: datetime,
) -> StageResult:
    from sr.onboarding.checklist import get_item

    c = cfg()
    gate_version = str(c["gate_version"])
    need = int(gate_config(gate_version)[str(c["target_id"])]["shadow_sessions_min"])
    me = get_item(checklist, "model_eval")["detail"]
    models = me["models"]
    sector, company = models[str(c["recipe"])], models[str(c["company_candidate_recipe"])]
    items: dict[str, tuple[str, dict[str, Any]]] = {}

    # 1 · shadow sessions of the new security
    sh = get_item(checklist, "shadow_days")
    have = security_shadow_sessions(conn, sector, security_id)
    if sh["status"] not in ("done", "waived"):
        detail = {"sessions": have, "needed": need, "model_version_id": sector, "security_id": security_id}
        if have < need:
            items["shadow_days"] = ("todo", detail)
            return StageResult(items, {}, [], f"Shadow {have} / {need} trading days ({security_id})")
        items["shadow_days"] = ("done", detail)

    # 2 · evaluate and submit once
    ap = get_item(checklist, "approval")
    sub = dict(ap["detail"] or {})
    cols: dict[str, Any] = {}
    if not sub.get("submitted_model_version_id"):
        live = live_direction_model(conn)
        if live is None:
            return StageResult(items, {}, ["No live direction model to compare against"])
        ev_sec = evaluate_candidate(conn, sector, live, dataset_version_id, now, version=gate_version)
        ev_co = evaluate_candidate(conn, company, sector, dataset_version_id, now, version=gate_version,
                                   comparator_in_shadow=True)  # fmt: skip
        ev_co_live = (
            evaluate_candidate(conn, company, live, dataset_version_id, now, version=gate_version)
            if _passed(ev_co)
            else None
        )
        company_on = _passed(ev_co) and ev_co_live is not None and _passed(ev_co_live)
        chosen, chosen_ev = (company, ev_co_live) if company_on and ev_co_live else (sector, ev_sec)
        offset = {
            "evaluation_id": ev_co.evaluation_id,
            "gate_result": ev_co.gate.result,
            "failed_conditions": ev_co.gate.failed_conditions,
            "vs_live_evaluation_id": None if ev_co_live is None else ev_co_live.evaluation_id,
            "enabled": company_on,
        }
        base = {
            "live_model_version_id": live,
            "evaluation_id": chosen_ev.evaluation_id,
            "gate_result": chosen_ev.gate.result,
            "failed_conditions": chosen_ev.gate.failed_conditions,
            "company_score": chosen_ev.comparison.groups.get(f"security:{security_id}"),
            "company_offset": offset,
            "param_policy": "company_offset_candidate" if company_on else "market_sector_only",
        }
        if not _passed(chosen_ev):
            why = [f"Shadow evaluation failed the gate: {', '.join(chosen_ev.gate.failed_conditions)}"]
            items["approval"] = ("todo", base | {"reasons": why})
            return StageResult(items, {}, why)
        cols = {"model_version_id": chosen, "param_policy": base["param_policy"]}
        # the submit function reads onboarding_requests.model_version_id for the per-security shadow count
        conn.execute(
            "update onboarding_requests set model_version_id = %s, param_policy = %s::param_policy "
            "where onboarding_id = %s",
            (chosen, base["param_policy"], onboarding_id),
        )
        deploy.submit(conn, chosen, chosen_ev.evaluation_id, requested_by,
                      note=f"onboarding {security_id}: {have} shadow sessions, {base['param_policy']}")  # fmt: skip
        if not company_on and load("onboarding")["shadow"]["reject_failed_company_candidate"]:
            if _status(conn, company) in ("candidate", "shadow"):
                deploy.reject(conn, company, "system:onboarding",
                              f"D-36: company offset not enabled ({', '.join(ev_co.gate.failed_conditions) or ev_co.gate.result})")  # fmt: skip
        sub = base | {
            "submitted_model_version_id": chosen,
            "submitted_by": requested_by,
            "submitted_at": now.isoformat(),
        }
        items["approval"] = ("todo", sub)

    # 3 · wait for the reviewer
    chosen = str(sub["submitted_model_version_id"])
    st = _status(conn, chosen)
    dep = deploy.active_deployment(conn, str(c["target_id"]))
    if st == "live" and dep is not None and dep["to_model_version_id"] == chosen:
        ev = conn.execute(
            "select actor, at from model_review_events where model_version_id = %s and action = 'approve' "
            "order by at desc limit 1",
            (chosen,),
        ).fetchone()
        sub |= {"deployment_id": dep["deployment_id"], "approved_by": ev["actor"] if ev else None,
                "approved_at": ev["at"].isoformat() if ev else None}  # fmt: skip
        items["approval"] = ("done", sub)
        return StageResult(items, cols | {"approved_by": sub["approved_by"]}, [])
    if st in ("rejected", "retired", "rolled_back"):
        why = [f"Approval not passed: model {chosen} is {st}"]
        items["approval"] = ("failed", sub | {"reasons": why})
        return StageResult(items, cols, why)
    items.setdefault("approval", ("todo", sub))
    return StageResult(items, cols, [], f"Submitted for approval ({chosen}); waiting for a reviewer")
