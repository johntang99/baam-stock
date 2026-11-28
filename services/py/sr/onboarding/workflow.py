"""advance_onboarding (DC §6.1; DP 2.09-2.10; MP §3 A; AC-32; OQ-64).

One call runs the automatic work of the current stage, records the checklist and the audit trail, then:
- moves to the next stage when every item of the stage is done or waived;
- waits when a person has to act (profile review);
- blocks with every reason when an item failed (an alert opens; `unblock_onboarding` returns to this stage once
  the items are fixed or waived by an admin).
Stages after `data_validated` (training, shadow, approval) arrive with DP 3.08 / 3.09.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sr.config import load
from sr.db import Conn, jsonb
from sr.evidence.sources.transport import Transport
from sr.evidence.storage import LocalDocStorage
from sr.ids import new_id
from sr.llm.profile import ProfileDrafter
from sr.onboarding import backfill as bf
from sr.onboarding import profile_draft, resolve, sources, validate
from sr.onboarding.checklist import audit, get_item, initial_checklist, items_for, set_item
from sr.timeguard import ensure_utc


@dataclass
class OnboardingContext:
    transport: Transport  # SEC files (live: identified User-Agent; tests: archive)
    history: bf.HistoryProvider | None = None  # market-data history (D-13; synthetic until then)
    drafter: ProfileDrafter | None = None  # None: no LLM draft (paid calls need approval)
    storage: LocalDocStorage | None = None


@dataclass(frozen=True)
class Advance:
    onboarding_id: str
    stage_before: str
    stage_after: str
    outcome: str  # advanced | waiting | blocked | not_implemented | noop
    notes: list[str] = field(default_factory=list)


def _row(conn: Conn, oid: str) -> dict[str, Any]:
    r = conn.execute(
        "select * from onboarding_requests where onboarding_id = %s for update", (oid,)
    ).fetchone()
    if r is None:
        raise KeyError(oid)
    return dict(r)


def _security(conn: Conn, ticker: str) -> dict[str, Any] | None:
    r = conn.execute(
        """select s.security_id, s.company_id, c.cik from security_identifiers i join securities s using (security_id)
             join companies c using (company_id) where i.id_type = 'ticker' and i.value = %s and i.valid_to is null""",
        (ticker,),
    ).fetchone()
    return dict(r) if r else None


def _save(conn: Conn, oid: str, row: dict[str, Any], **cols: Any) -> None:
    cols = {"checklist": jsonb(row["checklist"]), **cols}
    sets = ", ".join(f"{k} = %s" + ("::onboarding_stage" if k == "stage" else "") for k in cols)
    conn.execute(f"update onboarding_requests set {sets} where onboarding_id = %s", [*cols.values(), oid])


def _block(
    conn: Conn, oid: str, row: dict[str, Any], reasons: list[str], actor: str, now: datetime
) -> Advance:
    msg = "；".join(reasons)[:900]
    _save(conn, oid, row, stage="blocked", blocked_reason=msg)
    audit(conn, oid, "blocked", actor, now, row["stage"], "blocked", reason=msg, detail={"reasons": reasons})
    conn.execute(
        """insert into alerts (alert_id, severity, kind, ref, opened_at, message)
           values (%s, 'warning', 'onboarding_blocked', %s, %s, %s)""",
        (new_id("alert"), oid, now, f"{row['ticker']} 接入受阻：{msg}"[:1000]),
    )
    return Advance(oid, row["stage"], "blocked", "blocked", reasons)


def _next(stage: str) -> str:
    st = load("onboarding")["stages"]
    return str(st[st.index(stage) + 1])


def _stage_done(row: dict[str, Any]) -> bool:
    return all(get_item(row["checklist"], i)["status"] in ("done", "waived") for i in items_for(row["stage"]))


def advance_onboarding(conn: Conn, oid: str, ctx: OnboardingContext, actor: str, now: datetime) -> Advance:
    t = ensure_utc(now, "now").to_pydatetime()
    with conn.transaction():
        row = _row(conn, oid)
        stage = row["stage"]
        if stage in ("blocked", "rejected", "active", "paused"):
            return Advance(oid, stage, stage, "noop", [f"stage {stage}: nothing to run"])
        if not row["checklist"]:
            row["checklist"] = initial_checklist()
        cl = row["checklist"]
        notes: list[str] = []
        cfg = load("onboarding")

        if stage == "draft":
            r = resolve.resolve(row["ticker"], ctx.transport)
            if r.status != "resolved":
                set_item(cl, "identifiers", "failed", resolve.as_evidence(r, None, None, False, t))
                return _block(conn, oid, row, [f"标识解析失败：{r.status}（{'; '.join(r.notes)}）"], actor, t)
            co_id, sec_id, created = resolve.apply(conn, r, t.date())
            set_item(cl, "identifiers", "done", resolve.as_evidence(r, co_id, sec_id, created, t))
            row_cols: dict[str, Any] = {"cik": r.cik, "primary_exchange": r.exchange}
            conn.execute(
                "update onboarding_requests set cik = %s, primary_exchange = %s::exchange_code where onboarding_id = %s",
                (row_cols["cik"], row_cols["primary_exchange"], oid),
            )

        elif stage == "profile_review":
            item = get_item(cl, "profile")
            if item["status"] not in ("done", "waived") and not item["detail"].get("draft"):
                ident = get_item(cl, "identifiers")["detail"]
                d = profile_draft.draft(
                    conn,
                    ctx.transport,
                    ctx.drafter,
                    ident["cik"],
                    ident["company_id"],
                    ident["industry_template"],
                    t,
                    ctx.storage,
                )
                set_item(cl, "profile", "todo", {"draft": d})
                audit(
                    conn,
                    oid,
                    "profile_drafted",
                    actor,
                    t,
                    stage,
                    stage,
                    item="profile",
                    detail={k: d.get(k) for k in ("llm_call_id", "llm_status", "note", "source")},
                )
            if not _stage_done(row):
                _save(conn, oid, row)
                return Advance(
                    oid, stage, stage, "waiting", ["profile draft ready: waiting for the reviewer's approval"]
                )

        elif stage == "sources_configured":
            sec = _security(conn, row["ticker"])
            assert sec is not None
            prof = conn.execute(
                "select * from company_profile_versions where profile_version_id = %s",
                (row["profile_version_id"],),
            ).fetchone()
            tpl = (
                prof["industry_template"]
                if prof
                else get_item(cl, "identifiers")["detail"].get("industry_template", "generic")
            )
            st, ev = sources.basket(conn, sec["security_id"], tpl, t)
            set_item(cl, "benchmark", st, ev)
            st2, ev2 = sources.sources(sec["cik"], dict(prof) if prof else None, tpl)
            set_item(cl, "sources", st2, ev2)
            if ev.get("benchmark_version_id"):
                conn.execute(
                    "update onboarding_requests set benchmark_version_id = %s where onboarding_id = %s",
                    (ev["benchmark_version_id"], oid),
                )
            failed = [
                e.get("reason", i)
                for i, (s, e) in {"benchmark": (st, ev), "sources": (st2, ev2)}.items()
                if s == "failed"
            ]
            if failed:
                return _block(conn, oid, row, [str(f) for f in failed], actor, t)

        elif stage == "backfilling":
            if ctx.history is None:
                _save(conn, oid, row)
                return Advance(
                    oid,
                    stage,
                    stage,
                    "waiting",
                    ["no market-data history provider (D-13 vendor not selected)"],
                )
            sec = _security(conn, row["ticker"])
            assert sec is not None
            basket = get_item(cl, "benchmark")["detail"].get("constituents") or []
            rep = bf.backfill_report(conn, ctx.history, sec["security_id"], sec["company_id"], basket, t)
            complete = all(k in rep for k in bf.REPORT_FIELDS)
            set_item(cl, "backfill_quotes", "done" if complete else "failed", {"report_complete": complete})
            conn.execute(
                "update onboarding_requests set backfill_report = %s where onboarding_id = %s",
                (jsonb(rep), oid),
            )
            row["backfill_report"] = rep

        elif stage == "data_validated":
            rep = row["backfill_report"] or {}
            results = validate.check(conn, rep)
            for item_name, (item_status, item_detail) in results.items():
                set_item(cl, item_name, item_status, item_detail)
            why = validate.reasons(results, cl)
            if why:
                return _block(conn, oid, row, why, actor, t)
            if stage == cfg["implemented_through"]:
                _save(conn, oid, row)
                audit(conn, oid, "item_status", actor, t, stage, stage, detail={"validated": True})
                return Advance(
                    oid, stage, stage, "not_implemented", ["数据校验通过；训练阶段随 Phase 3（DP 3.08）开放"]
                )

        else:
            return Advance(
                oid, stage, stage, "not_implemented", [f"stage {stage} arrives with Phase 3 (DP 3.08 / 3.09)"]
            )

        if not _stage_done(row):
            _save(conn, oid, row)
            return Advance(oid, stage, stage, "waiting", notes or ["checklist items still open"])
        nxt = _next(stage)
        _save(conn, oid, row, stage=nxt)
        audit(conn, oid, "stage_advanced", actor, t, stage, nxt)
        return Advance(oid, stage, nxt, "advanced", notes)
