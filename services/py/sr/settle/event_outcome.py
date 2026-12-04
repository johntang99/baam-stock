"""Event outcome settlement and conditional forecasts (DP 2.17-2.18; AC-43..45; D-39; DC §3.7, §5; OQ-66).

Event track — a question with a deadline ("will the deal close before 2026-12-31 23:59 ET?"):
- only the target's resolving milestones settle it (config/event_outcome.yaml maps milestone -> outcome), so a
  `regulatory_clearance` milestone never settles "closing" (AC-44);
- a milestone counts once official sources (`confirm_sources`: company 8-K, regulator release, court order …)
  confirm it with `primary_confirmed` evidence visible at the settlement run;
- `public_confirmation_at` = when the confirming official document was published, `legal_effective_at` = the
  milestone's own time (can be earlier or later); the deadline is judged on `public_confirmation_at`;
- two official sources disagreeing (different outcomes, or official evidence marked `conflicting`) ->
  `manual_review`: nothing is written, a person settles it with `resolve_manually`;
- deadline (+ grace for late-ingested documents) passed with no resolving milestone -> `no_confirmation`
  (a normal outcome, not unsettleable); a milestone reported only by non-official sources -> unsettleable /
  `source_unverifiable`.

Conditional track — "if the deal is terminated, NVDA vs basket to the close":
- `awaiting_trigger` until the condition event resolves to `condition_outcome` before `trigger_deadline_at`;
- then t0 = first sync qualifying quote after the trigger's public confirmation (the next open when it came
  outside regular hours or too close to the close), status `awaiting_settlement`, settled like regular_to_close
  with `triggered = true`;
- never triggered by the deadline -> `not_triggered`, `triggered = false`: outside the hit-rate denominator,
  counted only in trigger_rate.

Everything is point-in-time: evidence that became available after `as_of` is invisible. Settlements are
append-only (sr.settle.settle.append_settlement).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.metrics import brier
from sr.events.reaction import persist_quotes, quote_id, quote_row
from sr.marketdata.sync import find_first_sync_qualifying
from sr.settle.settle import SettleResult, append_settlement, compute, weights_for
from sr.timeguard import ensure_utc


def _cfg() -> dict[str, Any]:
    return load("event_outcome")


def _utc(t: Any, name: str) -> datetime:
    return ensure_utc(t, name).to_pydatetime()


# ---------------------------------------------------------------- targets
def define_event_target(
    conn: Conn,
    target_row_id: str,
    event_id: str,
    question: str,
    deadline_at: datetime,
    classes: list[str],
    resolving_milestones: list[str],
    confirm_sources: list[str],
    decision_body: str | None = None,
    min_confirmations: int = 1,
) -> str:
    """An event-outcome question (DC prediction_targets, track event_outcome, output scenarios)."""
    cfg = _cfg()
    nores = str(cfg["no_result_class"])
    unknown = [m for m in resolving_milestones if m not in cfg["outcome_by_milestone"]]
    if unknown:
        raise ValueError(f"no outcome mapped for milestones {unknown}")
    mapped = {cfg["outcome_by_milestone"][m] for m in resolving_milestones}
    if not mapped <= set(classes) or nores not in classes:
        raise ValueError(f"classes {classes} must cover {sorted(mapped)} and {nores}")
    bad = set(confirm_sources) - set(cfg["confirm_source_by_kind"].values()) - {"official_registry"}
    if bad:
        raise ValueError(f"unknown confirm sources {sorted(bad)}")
    resolution = {
        "resolving_milestones": resolving_milestones,
        "confirm_sources": confirm_sources,
        "min_confirmations": min_confirmations,
        "decision_body": decision_body,
        "public_confirmation_rule": "first official public confirmation",
        "legal_effective_rule": "legal effective time (may be later than public confirmation)",
        "outcome_conflict_rule": "official sources conflict → manual_review",
    }
    conn.execute(
        """insert into prediction_targets (target_row_id, target_id, target_definition_version, track, classes,
             output_kind, window_rule, event_id, question, deadline_at, deadline_tz, confirm_sources,
             outcome_resolution, no_result_rule, invalid_rules_version)
           values (%s, 'event_outcome', %s, 'event_outcome', %s, 'scenarios', %s, %s, %s, %s, 'America/New_York', %s,
             %s, %s, %s) on conflict (target_row_id) do nothing""",
        (
            target_row_id,
            load("targets")["target_definition_version"],
            classes,
            jsonb({"type": "event_deadline", "grace_min": int(cfg["no_result_grace_min"])}),
            event_id,
            question,
            _utc(deadline_at, "deadline_at"),
            confirm_sources,
            jsonb(resolution),
            f"no resolving milestone by the deadline → {nores} (not unsettleable); sources cannot be verified → unsettleable",
            load("targets")["invalid_rules_version"],
        ),
    )
    return target_row_id


def define_conditional_target(
    conn: Conn,
    target_row_id: str,
    condition_event_id: str,
    condition_outcome: str,
    trigger_deadline_at: datetime,
    inner_target_id: str = "regular_to_close",
    confirm_sources: list[str] | None = None,
) -> str:
    """A conditional scenario (D-39): the inner stock-reaction target, measured only if the condition happens."""
    inner = next(t for t in load("targets")["targets"] if t["target_id"] == inner_target_id)
    if inner_target_id != "regular_to_close":
        raise ValueError("conditional forecasts support inner_target_id = regular_to_close (eo-0.1)")
    cfg = _cfg()
    if condition_outcome not in cfg["outcome_by_milestone"].values():
        raise ValueError(f"unknown condition_outcome {condition_outcome}")
    cond = {
        "condition_event_id": condition_event_id,
        "condition_outcome": condition_outcome,
        "trigger_deadline_at": _utc(trigger_deadline_at, "trigger_deadline_at").isoformat(),
        "quote_rule_after_trigger": "starts at the first synchronized qualifying quote after the trigger",
        "inner_target_id": inner_target_id,
        "confirm_sources": confirm_sources or sorted(set(cfg["confirm_source_by_kind"].values())),
    }
    conn.execute(
        """insert into prediction_targets (target_row_id, target_id, target_definition_version, track, classes,
             threshold_rule, output_kind, window_rule, min_remaining_min, event_id, condition, invalid_rules_version)
           values (%s, %s, %s, 'conditional_scenario', %s, %s, 'class_probs', %s, %s, %s, %s, %s)
           on conflict (target_row_id) do nothing""",
        (
            target_row_id,
            inner_target_id,
            load("targets")["target_definition_version"],
            inner["classes"],
            jsonb(inner["threshold_rule"]),
            jsonb({**inner["window_rule"], "start": cfg["conditional"]["start_rule"]}),
            inner["min_remaining_min"],
            condition_event_id,
            jsonb(cond),
            load("targets")["invalid_rules_version"],
        ),
    )
    return target_row_id


def target(conn: Conn, target_row_id: str) -> dict[str, Any]:
    r = conn.execute("select * from prediction_targets where target_row_id = %s", (target_row_id,)).fetchone()
    if r is None:
        raise KeyError(target_row_id)
    return dict(r)


# ---------------------------------------------------------------- resolution
@dataclass(frozen=True)
class Confirmation:
    outcome: str
    milestone_id: str
    milestone_type: str
    public_confirmation_at: datetime
    legal_effective_at: datetime | None
    evidence_ids: list[str]
    sources: list[str]


@dataclass
class Resolution:
    status: Literal["resolved", "no_confirmation", "manual_review", "unverifiable", "pending"]
    outcome: str | None = None
    confirmation: Confirmation | None = None
    late: list[Confirmation] = field(default_factory=list)  # confirmed only after the deadline
    detail: str = ""


def resolve(
    conn: Conn,
    event_id: str,
    resolving_milestones: list[str],
    confirm_sources: list[str],
    deadline_at: datetime,
    as_of: datetime,
    min_confirmations: int = 1,
) -> Resolution:
    cfg = _cfg()
    as_of = _utc(as_of, "as_of")
    deadline = _utc(deadline_at, "deadline_at")
    by_kind: dict[str, str] = cfg["confirm_source_by_kind"]
    strong = set(cfg["confirming_verification_status"])
    ms = conn.execute(
        """select milestone_id, milestone_type, actual_at, evidence_ids from event_milestones
            where event_id = %s and milestone_type = any(%s) and status = 'occurred' order by milestone_id""",
        (event_id, resolving_milestones),
    ).fetchall()
    confirmed: list[Confirmation] = []
    conflicts: list[str] = []
    unverified: list[str] = []
    for m in ms:
        ev = conn.execute(
            """select e.evidence_id, e.verification_status::text as vs, e.independent_origin_key as origin,
                      e.available_at, coalesce(v.source_published_at, e.available_at) as published_at,
                      ds.kind::text as kind
                 from event_evidence e join source_document_versions v using (doc_version_id)
                 join source_documents d on d.doc_id = v.doc_id join data_sources ds on ds.source_id = d.source_id
                where e.evidence_id = any(%s) and e.available_at <= %s and e.visibility = 'public'
                order by published_at, e.evidence_id""",
            (list(m["evidence_ids"] or []), as_of),
        ).fetchall()
        if not ev:
            continue  # nothing visible yet: the milestone does not exist as of this run
        official = [r for r in ev if by_kind.get(r["kind"]) in confirm_sources]
        if any(r["vs"] == "conflicting" for r in official):
            conflicts.append(f"{m['milestone_type']}: official-source evidence marked conflicting")
            continue
        good = [r for r in official if r["vs"] in strong]
        origins: dict[str, dict[str, Any]] = {}
        for r in good:
            origins.setdefault(r["origin"], r)  # earliest per independent origin
        if len(origins) < min_confirmations:
            unverified.append(m["milestone_type"])
            continue
        firsts = sorted(origins.values(), key=lambda r: (r["published_at"], r["evidence_id"]))
        confirmed.append(
            Confirmation(
                outcome=str(cfg["outcome_by_milestone"][m["milestone_type"]]),
                milestone_id=m["milestone_id"],
                milestone_type=m["milestone_type"],
                public_confirmation_at=_utc(firsts[min_confirmations - 1]["published_at"], "published_at"),
                legal_effective_at=_utc(m["actual_at"], "actual_at") if m["actual_at"] else None,
                evidence_ids=[r["evidence_id"] for r in good],
                sources=sorted({by_kind[r["kind"]] for r in good}),
            )
        )
    in_time = sorted(
        (c for c in confirmed if c.public_confirmation_at <= deadline), key=lambda c: c.public_confirmation_at
    )
    late = [c for c in confirmed if c.public_confirmation_at > deadline]
    outcomes = sorted({c.outcome for c in in_time})
    if conflicts or len(outcomes) > 1:
        why = conflicts + (
            [f"official sources give different outcomes: {', '.join(outcomes)}"] if len(outcomes) > 1 else []
        )
        return Resolution("manual_review", detail="; ".join(why))
    if in_time:
        return Resolution("resolved", in_time[0].outcome, in_time[0], late)
    grace = timedelta(minutes=int(cfg["no_result_grace_min"]))
    if as_of < deadline + grace:
        return Resolution(
            "pending", late=late, detail="deadline not reached (including the late-filing grace period)"
        )
    if unverified:
        return Resolution(
            "unverifiable",
            late=late,
            detail=f"{', '.join(unverified)} has only unofficial sources and cannot be verified",
        )
    return Resolution("no_confirmation", str(cfg["no_result_class"]), late=late)


# ---------------------------------------------------------------- event track
def _probs_fields(p: dict[str, Any], outcome: str) -> dict[str, Any]:
    probs = p.get("probabilities")
    if not probs or outcome not in probs:
        return {"hit": None, "brier": None}
    return {"hit": p["predicted_class"] == outcome, "brier": round(brier(probs, outcome, list(probs)), 9)}


def _empty() -> dict[str, Any]:
    return {
        "start_quote_id": None,
        "end_quote_id": None,
        "benchmark_start_quote_ids": [],
        "benchmark_end_quote_ids": [],
        "stock_return_pct": None,
        "benchmark_return_pct": None,
        "relative_return_pp": None,
        "outcome_class": None,
        "hit": None,
        "brier": None,
        "abs_relative_move_pp": None,
        "pinball_loss": None,
        "quantile_hits": None,
        "event_outcome": None,
        "settlement_evidence_ids": [],
        "public_confirmation_at": None,
        "legal_effective_at": None,
        "triggered": None,
        "triggered_at": None,
        "invalid_reason": None,
    }


def _et(t: datetime | None) -> str:
    from sr.calendar.calendar import ET

    return "—" if t is None else f"{t.astimezone(ET):%Y-%m-%d %H:%M} ET"


def settle_event(conn: Conn, p: dict[str, Any], as_of: datetime, settled_at: datetime | None) -> SettleResult:
    if p["status"] in ("abstained", "pending_evaluation"):
        return SettleResult("not_settleable", detail=str(p["status"]))
    tg = target(conn, p["target_row_id"])
    res = tg["outcome_resolution"] or {}
    r = resolve(
        conn,
        tg["event_id"] or p["event_id"],
        list(res.get("resolving_milestones") or []),
        list(tg["confirm_sources"] or res.get("confirm_sources") or []),
        tg["deadline_at"],
        as_of,
        int(res.get("min_confirmations") or 1),
    )
    if r.status == "pending":
        return SettleResult("not_due", detail=r.detail)
    if r.status == "manual_review":
        return SettleResult("manual_review", detail=r.detail)
    f = _empty()
    deadline = _utc(tg["deadline_at"], "deadline_at")
    if r.status == "unverifiable":
        f["invalid_reason"] = "source_unverifiable"
        return append_settlement(
            conn,
            p["prediction_id"],
            f,
            settled_at or as_of,
            f"Could not settle: {r.detail} (source_unverifiable).",
            "unsettleable",
        )
    c = r.confirmation or (r.late[0] if r.late else None)
    outcome = str(r.outcome)
    f |= {
        "event_outcome": outcome,
        "outcome_class": outcome,
        **_probs_fields(p, outcome),
        "settlement_evidence_ids": c.evidence_ids if c else [],
        "public_confirmation_at": c.public_confirmation_at if c else None,
        "legal_effective_at": c.legal_effective_at if c else None,
    }
    if r.status == "resolved" and c is not None:
        reason = (
            f"{c.milestone_type} publicly confirmed by official sources ({', '.join(c.sources)}) at {_et(c.public_confirmation_at)}, "
            f"legally effective {_et(c.legal_effective_at)}; before the deadline {_et(deadline)} → {outcome}."
        )
    elif c is not None:
        reason = (
            f"No official public confirmation before the deadline {_et(deadline)} → {outcome}; {c.milestone_type} was only "
            f"confirmed publicly at {_et(c.public_confirmation_at)} (legally effective {_et(c.legal_effective_at)}); judged by public confirmation time."
        )
    else:
        reason = f"No resolving milestone before the deadline {_et(deadline)} → {outcome}."
    return append_settlement(conn, p["prediction_id"], f, settled_at or as_of, reason, "settled")


def resolve_manually(
    conn: Conn,
    prediction_id: str,
    outcome: str,
    reviewer: str,
    at: datetime,
    note: str,
    evidence_ids: list[str] | None = None,
    public_confirmation_at: datetime | None = None,
    legal_effective_at: datetime | None = None,
) -> SettleResult:
    """A person settles a question the automatic rule sent to manual_review (recorded in reason_text)."""
    p = conn.execute("select * from predictions where prediction_id = %s", (prediction_id,)).fetchone()
    if p is None:
        raise KeyError(prediction_id)
    tg = target(conn, p["target_row_id"])
    if tg["track"] != "event_outcome" or outcome not in tg["classes"]:
        raise ValueError(f"{outcome} is not an outcome of {tg['target_row_id']}")
    f = _empty() | {
        "event_outcome": outcome,
        "outcome_class": outcome,
        **_probs_fields(dict(p), outcome),
        "settlement_evidence_ids": evidence_ids or [],
        "public_confirmation_at": _utc(public_confirmation_at, "pc") if public_confirmation_at else None,
        "legal_effective_at": _utc(legal_effective_at, "le") if legal_effective_at else None,
    }
    return append_settlement(
        conn, prediction_id, f, at, f"Manual review ({reviewer}) → {outcome}: {note}", "settled"
    )


# ---------------------------------------------------------------- conditional track
@dataclass(frozen=True)
class Trigger:
    status: Literal["triggered", "not_triggered", "pending", "manual_review", "unverifiable"]
    triggered_at: datetime | None = None
    confirmation: Confirmation | None = None
    detail: str = ""


def check_trigger(conn: Conn, p: dict[str, Any], as_of: datetime) -> Trigger:
    tg = target(conn, p["target_row_id"])
    cond = tg["condition"]
    cfg = _cfg()
    want = cond["condition_outcome"]
    r = resolve(
        conn,
        cond["condition_event_id"],
        list(cfg["outcome_by_milestone"]),
        list(cond.get("confirm_sources") or cfg["confirm_source_by_kind"].values()),
        _utc(cond["trigger_deadline_at"], "trigger_deadline_at"),
        as_of,
    )
    if r.status == "manual_review":
        return Trigger("manual_review", detail=r.detail)
    if r.status == "resolved" and r.outcome == want and r.confirmation:
        return Trigger("triggered", r.confirmation.public_confirmation_at, r.confirmation)
    if r.status == "pending":
        return Trigger("pending", detail=r.detail)
    if r.status == "unverifiable":
        return Trigger("unverifiable", detail=r.detail)
    seen = r.outcome if r.status == "resolved" else "no resolving milestone"
    return Trigger(
        "not_triggered", detail=f"condition {want} did not occur before the deadline (event outcome: {seen})"
    )


def search_start(p: dict[str, Any], tg: dict[str, Any], triggered_at: datetime) -> datetime:
    """Where the t0 search begins: the trigger, or the next open when outside hours / too close to the close."""
    cal = get_calendar()
    s = cal.session_for_instant(triggered_at)
    need = timedelta(minutes=int(tg["min_remaining_min"] or 0))
    if s.is_open and s.open_at is not None and s.close_at is not None:
        if triggered_at < s.open_at:
            return s.open_at
        if triggered_at <= s.close_at - need:
            return triggered_at
    nxt = cal.next_open_session_after(triggered_at)
    assert nxt.open_at is not None
    return nxt.open_at


def quote_window(conn: Conn, p: dict[str, Any], as_of: datetime) -> tuple[datetime, datetime] | None:
    """The quotes a conditional settlement run needs (for the job handler), or None when it needs none."""
    warm = timedelta(minutes=int(load("quote_rules")["qualifying"]["median_spread_window_min"]))
    as_of = _utc(as_of, "as_of")
    if p["t0_quote_id"] is not None and p["target_end_at"] is not None:
        t0 = conn.execute(
            "select quote_ts from reference_quotes where quote_id = %s", (p["t0_quote_id"],)
        ).fetchone()
        assert t0 is not None
        return t0["quote_ts"] - warm, min(_utc(p["target_end_at"], "end") + timedelta(seconds=31), as_of)
    t = check_trigger(conn, p, as_of)
    if t.status != "triggered" or t.triggered_at is None:
        return None
    start = search_start(p, target(conn, p["target_row_id"]), t.triggered_at)
    wait = int(load("quote_rules")["sync"]["start_max_wait_s"])
    return start - warm, min(start + timedelta(seconds=wait + 1), as_of)


def settle_conditional(
    conn: Conn,
    p: dict[str, Any],
    quotes: pd.DataFrame,
    as_of: datetime,
    settled_at: datetime | None,
    vendor_source_id: str | None = None,
) -> SettleResult:
    if p["status"] in ("abstained", "pending_evaluation", "not_triggered"):
        return SettleResult("not_settleable", detail=str(p["status"]))
    as_of = _utc(as_of, "as_of")
    pid = p["prediction_id"]
    if p["status"] == "published":  # DC §5: a published conditional forecast waits for its trigger
        conn.execute(
            "update predictions set status = 'awaiting_trigger' where prediction_id = %s and status = 'published'",
            (pid,),
        )
        p["status"] = "awaiting_trigger"
    t = check_trigger(conn, p, as_of)
    if t.status in ("pending", "manual_review"):
        return SettleResult("not_due" if t.status == "pending" else "manual_review", detail=t.detail)
    if t.status in ("not_triggered", "unverifiable"):
        if p["t0_quote_id"] is not None:
            raise AssertionError(f"{pid}: trigger no longer visible after t0 was attached")
        f = _empty() | {"triggered": False}
        if t.status == "unverifiable":
            f |= {"triggered": None, "invalid_reason": "source_unverifiable"}
            return append_settlement(
                conn,
                pid,
                f,
                settled_at or as_of,
                f"Could not settle: {t.detail} (source_unverifiable).",
                "unsettleable",
            )
        return append_settlement(
            conn,
            pid,
            f,
            settled_at or as_of,
            f"{t.detail} → not_triggered: counts toward the trigger rate only, not the hit rate.",
            "not_triggered",
        )
    assert t.triggered_at is not None and t.confirmation is not None
    tg = target(conn, p["target_row_id"])
    w = weights_for(conn, p["locked"]["benchmark_version_id"])
    trig = {
        "triggered": True,
        "triggered_at": t.triggered_at,
        "settlement_evidence_ids": t.confirmation.evidence_ids,
        "public_confirmation_at": t.confirmation.public_confirmation_at,
        "legal_effective_at": t.confirmation.legal_effective_at,
    }
    if p["t0_quote_id"] is None:
        start = search_start(p, tg, t.triggered_at)
        sync = load("quote_rules")["sync"]
        if start + timedelta(seconds=int(sync["start_max_wait_s"])) > as_of:
            return SettleResult("not_due", detail="triggered; t0 search window still open")
        r = find_first_sync_qualifying(
            start,
            p["security_id"],
            list(w),
            int(sync["tolerance_ms"]),
            int(sync["start_max_wait_s"]),
            quotes=quotes,
            as_of=as_of,
        )
        if r.status != "ok" or r.sample_ts is None or r.quote is None:
            f = _empty() | trig | {"invalid_reason": "no_sync_start_quote"}
            return append_settlement(
                conn,
                pid,
                f,
                settled_at or as_of,
                f"Condition triggered at {_et(t.triggered_at)}, but no synchronized qualifying quote within 30 s to start (no_sync_start_quote).",
                "unsettleable",
            )
        rule = load("quote_rules")["quote_rule_version"]
        vendor = vendor_source_id or str(load("reaction")["vendor_source_id"])
        persist_quotes(
            conn,
            [quote_row(r.quote, r.sample_ts, vendor, rule)]
            + [quote_row(c, r.sample_ts, vendor, rule) for c in r.constituent_quotes.values()],
        )
        close = get_calendar().session_for_instant(r.sample_ts.to_pydatetime()).close_at
        conn.execute(
            """update predictions set t0_quote_id = %s, t0_benchmark_quote_ids = %s, target_end_at = %s,
                      status = 'awaiting_settlement' where prediction_id = %s""",
            (
                quote_id(p["security_id"], r.sample_ts),
                sorted(quote_id(c, r.sample_ts) for c in r.constituent_quotes),
                close,
                pid,
            ),
        )
        row = conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone()
        assert row is not None
        p = dict(row)
    fields = compute(conn, p, quotes, as_of, vendor_source_id)
    if fields is None:
        return SettleResult("not_due", detail="triggered; window not over")
    fields.pop("_corporate_actions", None)
    f = _empty() | fields | trig
    if f["invalid_reason"]:
        reason = f"Condition triggered at {_et(t.triggered_at)}; could not settle ({f['invalid_reason']})."
        status = "unsettleable"
    else:
        hit = "hit" if f["hit"] else "miss"
        reason = (
            f"Condition {t.confirmation.outcome} publicly confirmed at {_et(t.triggered_at)} (triggered); from the start to the close, relative to the basket "
            f"{f['relative_return_pp']:+.3f}pp, threshold ±{float(p['threshold_pp']):.3f}pp → {f['outcome_class']}; "
            f"forecast {p['predicted_class']}, {hit}."
        )
        status = "settled"
    return append_settlement(conn, pid, f, settled_at or as_of, reason, status)


def settle_track(
    conn: Conn,
    p: dict[str, Any],
    track: str,
    quotes: pd.DataFrame,
    as_of: datetime,
    settled_at: datetime | None,
    vendor_source_id: str | None = None,
) -> SettleResult:
    if track == "event_outcome":
        return settle_event(conn, p, as_of, settled_at)
    if track == "conditional_scenario":
        if len(quotes) and "received_at" in quotes:
            from sr.timeguard import assert_not_after

            assert_not_after(quotes["received_at"], as_of, "settlement quotes")
        return settle_conditional(conn, p, quotes, as_of, settled_at, vendor_source_id)
    raise ValueError(f"unknown track {track}")


def trigger_rate(conn: Conn, target_row_ids: list[str] | None = None) -> dict[str, Any]:
    """trigger_rate over reporting settlements of conditional forecasts (DC metric trigger_rate)."""
    rows = conn.execute(
        """select s.triggered from prediction_settlements s join predictions p using (prediction_id)
             join prediction_targets t using (target_row_id)
            where s.is_reporting_version and t.track = 'conditional_scenario' and s.triggered is not null
              and (%s::text[] is null or p.target_row_id = any(%s::text[]))""",
        (target_row_ids, target_row_ids),
    ).fetchall()
    n = sum(1 for r in rows if r["triggered"])
    return {
        "metric": "trigger_rate",
        "value": (n / len(rows)) if rows else None,
        "triggered": n,
        "denominator": len(rows),
    }
