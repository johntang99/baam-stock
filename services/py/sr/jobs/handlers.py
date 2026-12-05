"""Job handlers for the live worker (DP 2.02-2.04; DC §6.1; OQ-58).

`make_handlers(ctx)` binds the handlers to one `LiveContext` (the quote store, previous closes, clock and optional
pipeline context). Every handler is idempotent: snapshots merge on watermarks, pipeline runs on their key,
settlement on its version rule, and event links / analyses on their own keys.

- build_snapshot: the snapshot at `payload.as_of` from quotes received by then; published_at = the clock. Also
                  moves the forecast-vs-actual rows of the security's open forecasts forward (DP 2.25).
- run_forecast:   the full pipeline for one sched-0.1 slot (`trigger_type = scheduled`); a late run is
                  `slot_missed` through the forecast rules, never reissued. With `prewarm: true` (DP 2.24) it only
                  builds the slot's run context ahead of time and records whether each target has a model.
                  The slot's forecast-vs-actual rows are written right after publishing.
- settle_due:     settles one prediction with the quotes that have arrived, then rebuilds its forecast-vs-actual
                  row and the accuracy rollups (DP 2.24-2.25, D-44).
- analyze_event:  dispatches a new document version to its template analyzer by source kind, adds read-through
                  links (DP 2.05), explains the event for each linked pilot security and queues event snapshots.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn
from sr.events.exposure import read_through_links
from sr.jobs.queue import Job
from sr.jobs.scheduler import enqueue_event_snapshot
from sr.marketdata.quote_rules import evaluate_quotes
from sr.pipeline.orchestrator import RunContext, _snapshot_quotes, run_pipeline
from sr.snapshot.builder import Trigger, benchmark_version, build_snapshot
from sr.timeguard import ensure_utc

Analyzer = Callable[[Conn, str, datetime], list[str]]  # (conn, doc_version_id, now) -> event ids


def _t(s: str) -> datetime:
    return ensure_utc(pd.Timestamp(s), "t").to_pydatetime()


def live_snapshot_quotes(store: Any, ids: list[str], as_of: datetime) -> pd.DataFrame:
    """Evaluated quotes for a snapshot. In regular hours only the warm-up + stale window is read (the market
    watermark falls back to the previous snapshot when nothing qualifies); outside them the Phase 1 read."""
    session = get_calendar().session_for_instant(as_of)
    if not (session.open_at and session.close_at and session.open_at <= as_of < session.close_at):
        return _snapshot_quotes(store, ids, as_of)
    warm = timedelta(minutes=int(load("quote_rules")["qualifying"]["median_spread_window_min"]))
    stale = timedelta(seconds=int(load("snapshot")["quality"]["stale_after_s"]))
    have = store.security_ids
    q = evaluate_quotes(store.quotes_1s([i for i in ids if i in have], as_of - warm - stale, as_of))
    return q[q["received_at"] <= pd.Timestamp(as_of)].reset_index(drop=True)


def policy_analyzer(conn: Conn, doc_version_id: str, now: datetime) -> list[str]:
    from sr.events.policy import process_policy_document

    out = process_policy_document(conn, doc_version_id, now, now)
    return [out.event_id] if out.event_id else []


def form4_analyzer(conn: Conn, doc_version_id: str, now: datetime) -> list[str]:
    from sr.evidence.insider import form4_analyzer as run

    return run(conn, doc_version_id, now)


DEFAULT_ANALYZERS: dict[str, Analyzer] = {
    "policy": policy_analyzer,
    "insider_filing": form4_analyzer,  # DP 2.21: Form 4 -> insider_transactions
}  # earnings needs the approved LLM run (1.18)


@dataclass
class LiveContext:
    store: Any  # LiveQuoteStore / ParquetQuoteStore: refuses reads past its clock
    prev_close: dict[str, float | None]
    clock: Callable[[], datetime]
    run_context: Callable[[datetime, timedelta], RunContext] | None = None  # (now, publish_lag) -> context
    analyzers: dict[str, Analyzer] = field(default_factory=lambda: dict(DEFAULT_ANALYZERS))
    onboarding: Any = None  # sr.onboarding.workflow.OnboardingContext (SEC transport, history, drafter)
    log: list[dict[str, Any]] = field(default_factory=list)
    prewarmed: dict[tuple[str, str], RunContext] = field(
        default_factory=dict
    )  # (security, slot time) -> context
    fva: bool = True  # rebuild forecast_vs_actual + rollups after publishing / settling (DP 2.24-2.25)
    fetcher: Any = (
        None  # sr.submissions.fetch.LinkFetcher for user submissions (DP 2.27); None -> live, guarded
    )
    daily_bars: Any = (
        None  # sr.marketdata.providers.alpaca.AlpacaDailyBars (OQ-88); None -> live (keys from env)
    )
    sec_transport: Any = None  # EDGAR transport for filings / fundamentals sync; None -> LiveTransport
    vix: Any = None  # sr.marketdata.providers.cboe.VixDaily (OQ-89); None -> Cboe's public file


def refresh_after(conn: Conn, ctx: LiveContext, prediction_ids: list[str], now: datetime) -> None:
    """Forecast-vs-actual rows for these predictions, then the rollups, as known at `now` (read-only to predictions)."""
    if not ctx.fva or not prediction_ids:
        return
    from sr.eval.fva import refresh_fva
    from sr.eval.rollups import refresh_rollups

    refresh_fva(conn, ctx.store, now, prediction_ids)
    refresh_rollups(conn, now)


def _shadow_partner(conn: Conn, model_version_id: str) -> str | None:
    """The model a shadow model ran next to (when nothing is deployed yet, the newest live-line model)."""
    r = conn.execute(
        """select lr.model_version_id from predictions p join prediction_runs r on r.run_id = p.run_id
             join predictions lp on lp.prediction_id = p.shadow_of_prediction_id
             join prediction_runs lr on lr.run_id = lp.run_id
            where r.model_version_id = %s order by p.published_at desc limit 1""",
        (model_version_id,),
    ).fetchone()
    return None if r is None else str(r["model_version_id"])


def make_handlers(ctx: LiveContext) -> dict[str, Callable[[Conn, Job, datetime], Any]]:
    def snapshot(conn: Conn, job: Job, now: datetime) -> None:
        p = job.payload
        sec, as_of = p["security_id"], _t(p["as_of"])
        day = get_calendar().session_for_instant(as_of).session_date
        _, w = benchmark_version(conn, sec, day)
        q = live_snapshot_quotes(ctx.store, [sec, *w], as_of)
        r = build_snapshot(
            conn, sec, Trigger(p["trigger_type"], p.get("trigger_ref"), as_of), q, ctx.prev_close, ctx.clock()
        )
        if ctx.fva:  # DP 2.25: open forecasts get / refresh their forecast-vs-actual row with each snapshot
            # (the actual curve starts once t0 is fixed; until then the row carries the forecast curve only)
            from sr.eval.fva import refresh_fva

            t = ensure_utc(ctx.clock(), "clock").to_pydatetime()
            open_ids = [
                x["prediction_id"]
                for x in conn.execute(
                    """select prediction_id from predictions where security_id = %s and status = 'published'
                          and published_at <= %s and coalesce(target_end_at, valid_until) > %s - interval '2 minutes'""",
                    (sec, t, t),
                ).fetchall()
            ]
            if open_ids:
                refresh_fva(conn, ctx.store, t, open_ids)
        ctx.log.append(
            {
                "job": "build_snapshot",
                "security_id": sec,
                "trigger_type": p["trigger_type"],
                "as_of": as_of,
                "snapshot_id": r.snapshot_id,
                "status": r.status,
                "published_at": r.row["published_at"],
            }
        )

    def forecast(conn: Conn, job: Job, now: datetime) -> None:
        if ctx.run_context is None:
            raise RuntimeError("run_forecast needs a run context (models, history)")
        p = job.payload
        at = _t(p["scheduled_for"])
        key = (p["security_id"], p["scheduled_for"])
        if p.get("prewarm"):  # DP 2.24: build the context before the slot; nothing is published here
            rc = ctx.run_context(at, timedelta(0))
            ctx.prewarmed[key] = rc
            ready = {
                t: (t in ("regular_60m", "regular_60m_move") and rc.models is not None) for t in p["targets"]
            }
            ctx.log.append(
                {
                    "job": "prewarm",
                    "security_id": p["security_id"],
                    "slot_id": p["slot_id"],
                    "model_ready": ready,
                }
            )
            return
        lag = max(ensure_utc(ctx.clock(), "clock").to_pydatetime() - at, timedelta(0)) + timedelta(
            milliseconds=600
        )
        warm = ctx.prewarmed.pop(key, None)
        rc = replace(warm, publish_lag=lag) if warm is not None else ctx.run_context(at, lag)
        res = run_pipeline(
            conn,
            [p["security_id"]],
            list(p["targets"]),
            "live",
            at,
            rc,
            trigger_type="scheduled",
        )
        refresh_after(conn, ctx, list(res.outputs.get("prediction_ids") or []), ctx.clock())
        ctx.log.append(
            {
                "job": "run_forecast",
                "security_id": p["security_id"],
                "slot_id": p["slot_id"],
                "pipeline_run_id": res.pipeline_run_id,
                "status": res.status,
                "prewarmed": warm is not None,
            }
        )

    def settle_due(conn: Conn, job: Job, now: datetime) -> None:
        from sr.settle.settle import settle, track_of, weights_for

        pid = job.payload["prediction_id"]
        pr = conn.execute("select * from predictions where prediction_id = %s", (pid,)).fetchone()
        if pr is None:
            raise KeyError(pid)
        t = ensure_utc(ctx.clock(), "clock").to_pydatetime()
        w = weights_for(conn, pr["locked"]["benchmark_version_id"])
        track = track_of(conn, pr["target_row_id"])
        if (
            track != "stock_reaction"
        ):  # DP 2.17-2.18: event questions need no quotes; conditional ones after the trigger
            from sr.settle.event_outcome import quote_window

            win = quote_window(conn, dict(pr), t) if track == "conditional_scenario" else None
            q = (
                evaluate_quotes(ctx.store.quotes_1s([pr["security_id"], *w], win[0], win[1]))
                if win
                else pd.DataFrame({"received_at": pd.Series([], dtype="datetime64[ns, UTC]")})
            )
            settle(conn, pid, q[q["received_at"] <= pd.Timestamp(t)].reset_index(drop=True), t)
            return
        warm = timedelta(minutes=int(load("quote_rules")["qualifying"]["median_spread_window_min"]))
        end = min(pr["published_at"] + timedelta(minutes=62), t)
        q = evaluate_quotes(ctx.store.quotes_1s([pr["security_id"], *w], pr["published_at"] - warm, end))
        settle(conn, pid, q[q["received_at"] <= pd.Timestamp(t)].reset_index(drop=True), t)
        refresh_after(conn, ctx, [pid], t)

    def analyze(conn: Conn, job: Job, now: datetime) -> None:
        dv = job.payload["doc_version_id"]
        row = conn.execute(
            """select ds.kind from source_document_versions v join source_documents d using (doc_id)
                join data_sources ds on ds.source_id = d.source_id where v.doc_version_id = %s""",
            (dv,),
        ).fetchone()
        kind = row["kind"] if row else None
        fn = ctx.analyzers.get(str(kind))
        t = ensure_utc(ctx.clock(), "clock").to_pydatetime()
        if fn is None:
            ctx.log.append(
                {"job": "analyze_event", "doc_version_id": dv, "skipped": f"no_analyzer_for_{kind}"}
            )
            return
        from sr.events.explain import anchor_at, evidence_for, publish_explanation, quotes_for

        for ev in fn(conn, dv, t):
            read_through_links(conn, ev, t)
            links = conn.execute(
                """select l.security_id from event_security_links l join securities s using (security_id)
                    where l.event_id = %s and s.coverage_tier = 'pilot' order by 1""",
                (ev,),
            ).fetchall()
            for lk in links:
                sec = lk[
                    "security_id"
                ]  # explanation versions dedupe on their own inputs (sr.events.versions)
                day = get_calendar().session_for_instant(t).session_date
                _, w = benchmark_version(conn, sec, day)
                q = quotes_for(ctx.store, sec, list(w), t, anchor_at(evidence_for(conn, ev, t)))
                publish_explanation(
                    conn, ev, sec, t, ensure_utc(ctx.clock(), "clock").to_pydatetime(), q, weights=w
                )
                enqueue_event_snapshot(conn, sec, ev, ensure_utc(ctx.clock(), "clock").to_pydatetime())
            ctx.log.append(
                {
                    "job": "analyze_event",
                    "doc_version_id": dv,
                    "event_id": ev,
                    "securities": [r["security_id"] for r in links],
                }
            )

    def pipeline(conn: Conn, job: Job, now: datetime) -> None:
        """A run requested from the page (request_pipeline_run): the queued row is adopted by its key."""
        if ctx.run_context is None:
            raise RuntimeError("pipeline_step needs a run context (models, history)")
        r = conn.execute(
            """select pipeline_run_id, security_ids, target_ids::text[] as target_ids, mode::text as mode, as_of,
                      status::text as status, trigger_type::text as trigger_type, requested_by,
                      reuse_policy::text as reuse_policy, base_run_id, submission_ids
                 from pipeline_runs where pipeline_run_id = %s""",
            (job.payload["pipeline_run_id"],),
        ).fetchone()
        if r is None:
            raise KeyError(job.payload["pipeline_run_id"])
        if r["status"] in ("cancelled", "succeeded", "partial"):
            return  # nothing to do (cancelled before it started, or already finished)
        res = run_pipeline(
            conn,
            list(r["security_ids"]),
            list(r["target_ids"]),
            r["mode"],
            r["as_of"],
            ctx.run_context(r["as_of"], timedelta(milliseconds=600)),
            trigger_type=r["trigger_type"],
            requested_by=r["requested_by"],
            reuse_policy=r["reuse_policy"],
            base_run_id=r["base_run_id"],
            submission_ids=list(r["submission_ids"] or []) or None,
        )
        ctx.log.append({"job": "pipeline_step", "pipeline_run_id": res.pipeline_run_id, "status": res.status})
        if res.status == "failed":  # the worker retries with backoff; the next try resumes at the failed step
            failed = [s for s in res.steps if s["status"] == "failed"]
            raise RuntimeError(f"pipeline run failed at {[s['step'] for s in failed]}")

    def onboarding(conn: Conn, job: Job, now: datetime) -> None:
        """One onboarding stage (DC §6.1 advance_onboarding). After an automatic advance the next stage is queued,
        so the flow only stops where a person must act (profile review, a block, Phase 3 stages)."""
        from sr.jobs.queue import enqueue
        from sr.onboarding.workflow import advance_onboarding

        if ctx.onboarding is None:
            raise RuntimeError("onboarding_step needs an onboarding context (SEC transport)")
        oid = job.payload["onboarding_id"]
        actor = str(job.payload.get("actor") or "system")
        res = advance_onboarding(
            conn, oid, ctx.onboarding, actor, ensure_utc(ctx.clock(), "clock").to_pydatetime()
        )
        ctx.log.append(
            {
                "job": "onboarding_step",
                "onboarding_id": oid,
                "outcome": res.outcome,
                "from": res.stage_before,
                "to": res.stage_after,
            }
        )
        if res.outcome == "advanced":
            enqueue(
                conn,
                "onboarding_step",
                {"onboarding_id": oid, "actor": actor},
                f"onb|{oid}|{res.stage_after}|auto",
                now,
            )
            conn.execute(
                "update jobs set onboarding_id = %s where idempotency_key = %s",
                (oid, f"onb|{oid}|{res.stage_after}|auto"),
            )

    def ingest(conn: Conn, job: Job, now: datetime) -> None:
        """`ingest_doc` with a `submission_id`: verify a user submission (DP 2.27, migration 0012)."""
        from sr.submissions.fetch import HttpLinkFetcher
        from sr.submissions.verify import verify_submission

        sid = job.payload.get("submission_id")
        if not sid:
            raise ValueError("ingest_doc payload needs a submission_id")
        if ctx.fetcher is None:
            lim = load("submissions")["limits"]
            ctx.fetcher = HttpLinkFetcher(float(lim["fetch_timeout_s"]), int(lim["max_fetch_bytes"]))
        v = verify_submission(conn, sid, ctx.fetcher, now)
        ctx.log.append({"job": "ingest_doc", "submission_id": sid, "status": v.status})

    def shadow_score(conn: Conn, job: Job, now: datetime) -> None:
        """DP 3.05: score every model in shadow against the live model on its settled shadow forecasts (one
        immutable evaluation each; unsettled windows are never included) and check the live model for regression.
        Payload: {target_id?, dataset_version_id?} (a dataset adds its holdout rows)."""
        from sr.eval.evaluation import evaluate_candidate
        from sr.forecast.shadow import shadow_models
        from sr.train.deploy import check_live_regression, deployed_model

        p = job.payload
        for target in [p["target_id"]] if p.get("target_id") else ["regular_60m", "regular_60m_move"]:
            live = deployed_model(conn, target)
            for mid in shadow_models(conn, target):
                comparator = live or _shadow_partner(conn, mid)
                if comparator is None:
                    continue
                try:
                    ev = evaluate_candidate(conn, mid, comparator, p.get("dataset_version_id"), now)
                    ctx.log.append({"job": "shadow_score", "model_version_id": mid, "evaluation_id": ev.evaluation_id,
                                    "gate_result": ev.gate.result})  # fmt: skip
                except ValueError as e:  # nothing settled yet
                    ctx.log.append({"job": "shadow_score", "model_version_id": mid, "skipped": str(e)})
        chk = check_live_regression(conn, now)
        if chk is not None:
            ctx.log.append({"job": "shadow_score", "regression": chk})
        # onboarding requests in shadow re-check their sessions / approval after every scored session (DP 3.08)
        from sr.jobs.queue import enqueue

        for r in conn.execute(
            "select onboarding_id, requested_by from onboarding_requests where stage = 'shadow' order by 1"
        ).fetchall():
            enqueue(conn, "onboarding_step", {"onboarding_id": r["onboarding_id"], "actor": "system"},
                    f"onb|{r['onboarding_id']}|shadow|{p.get('session_date') or now.date().isoformat()}", now)  # fmt: skip

    def train(conn: Conn, job: Job, now: datetime) -> None:
        """POST /api/admin/training-runs -> one training run (DP 3.07); same inputs return the existing run."""
        from sr.train.train import run_training

        p = job.payload
        r = run_training(conn, p["dataset_version_id"], recipe=p.get("recipe", "market_logit"), now=now)
        ctx.log.append(
            {"job": "train", "training_run_id": r.training_run_id, "status": r.status, "reused": r.reused}
        )

    def fva_daily(conn: Conn, job: Job, now: datetime) -> None:
        """DP 3.11 / 3.12 / 3.15: add the day's large errors to the review queue, check drift for each target (a drift
        opens an alert and a recalibration candidate in SHADOW, never a live change) and write the back-office
        report. Reads predictions and settlements only."""
        from sr.eval.drift import check_drift
        from sr.eval.residuals import build_report
        from sr.eval.review_queue import build_queue

        items = build_queue(conn, now)
        out: dict[str, Any] = {"job": "fva_daily", "review_items": len(items)}
        for target in ("regular_60m", "regular_60m_move"):
            d = check_drift(conn, target, now)
            rid, _ = build_report(conn, target, now)
            out[target] = {
                "drift": d.result,
                "recalibration": d.recalibration_model_version_id,
                "report_id": rid,
            }
        ctx.log.append(out)

    def compliance_check(conn: Conn, job: Job, now: datetime) -> None:
        """DP 3.13: one compliance run; findings open a `compliance` alert."""
        from sr.ops.compliance import run_checks

        r = run_checks(conn, now)
        ctx.log.append({"job": "compliance_check", "status": r.status, "n_findings": len(r.findings)})

    def horizon_publish(conn: Conn, job: Job, now: datetime) -> None:
        """DP 5.08: one security's 16:30 horizon forecasts (refuses to run while horizon.enabled is false)."""
        from sr.config import load
        from sr.horizon.forecast import publish_session

        if not load("horizon")["enabled"]:
            ctx.log.append({"job": "horizon_publish", "skipped": "horizon.enabled is false"})
            return
        p = job.payload
        r = publish_session(conn, p["security_id"], date.fromisoformat(p["session_date"]))
        ctx.log.append(
            {"job": "horizon_publish", "predictions": r.prediction_ids, "shadow": r.shadow_prediction_ids}
        )

    def horizon_settle(conn: Conn, job: Job, now: datetime) -> None:
        """DP 5.08: settle every horizon forecast whose window has ended (append-only; not_due ones wait)."""
        from sr.horizon.settle import HORIZON_ROWS
        from sr.horizon.settle import settle as settle_h

        rows = conn.execute(
            """select prediction_id from predictions where target_row_id = any(%s) and status = 'published'
                  and target_end_at <= %s order by prediction_id""",
            (list(HORIZON_ROWS), now),
        ).fetchall()
        res = [settle_h(conn, r["prediction_id"], now).status for r in rows]
        ctx.log.append({"job": "horizon_settle", "n": len(res), "settled": res.count("settled")})
        if "settled" in res:  # OQ-98: accuracy rollups (counts; BSS vs class_frequency from 30 settled)
            from sr.eval.rollups import refresh_rollups

            refresh_rollups(conn, now)

    def bars_daily(conn: Conn, job: Job, now: datetime) -> None:
        """OQ-88: append the session's daily bars from Alpaca's free SIP bars (with cash dividends) and the VIX from
        Cboe's file (OQ-89). Raises (so the queue retries with
        backoff) while a closed session's bar is still missing or a symbol is refused for an unlisted split."""
        from sr.marketdata.providers.alpaca import AlpacaDailyBars, update_daily_bars

        p = job.payload
        src = ctx.daily_bars or AlpacaDailyBars(clock=lambda: now)
        r = update_daily_bars(
            conn, src, ["sec_" + x.lower() for x in p["symbols"]], date.fromisoformat(p["session_date"])
        )
        ctx.log.append({"job": "bars_daily"} | r)
        from sr.marketdata.providers.cboe import VixDaily, update_vix

        v = update_vix(conn, ctx.vix or VixDaily(clock=lambda: now), date.fromisoformat(p["session_date"]))
        ctx.log.append({"job": "bars_daily", "vix": v})
        if r["missing"] or r["refused"] or v["missing_prev"]:
            raise RuntimeError(
                f"daily bars incomplete for {p['session_date']}: missing {r['missing']}, refused {sorted(r['refused'])}"
                + (f", VIX before the session not posted (last {v['last']})" if v["missing_prev"] else "")
            )

    def filings_sync(conn: Conn, job: Job, now: datetime) -> None:
        """OQ-86 / OQ-88: refresh the SEC filing calendar (earnings timing inputs) before the 16:30 forecasts."""
        from sr.evidence.filings import sync_calendar

        f = sync_calendar(transport=ctx.sec_transport)
        ctx.log.append({"job": "filings_sync", "rows": len(f)})

    def fundamentals_sync(conn: Conn, job: Job, now: datetime) -> None:
        """OQ-88: SEC companyfacts -> fundamental_snapshots (append-only) for the forecast securities."""
        from sr.horizon.fundamentals import sync_fundamentals

        r = sync_fundamentals(conn, job.payload["security_ids"], ctx.sec_transport)
        ctx.log.append({"job": "fundamentals_sync"} | r)

    def signal_paper(conn: Conn, job: Job, now: datetime) -> None:
        """DP 6.06: one definition's paper session (refuses while signals.paper_enabled is false)."""
        from sr.config import load
        from sr.signals.paper import run_paper_session

        if not load("signals")["paper_enabled"]:
            ctx.log.append({"job": "signal_paper", "skipped": "signals.paper_enabled is false"})
            return
        p = job.payload
        r = run_paper_session(conn, p["signal_definition_id"], date.fromisoformat(p["session_date"]), now)
        ctx.log.append(
            {
                "job": "signal_paper",
                "fills": r.fills,
                "signals": r.signals,
                "entries": r.entries,
                "exits": r.exits,
            }
        )

    return {
        "bars_daily": bars_daily,
        "filings_sync": filings_sync,
        "fundamentals_sync": fundamentals_sync,
        "signal_paper": signal_paper,
        "horizon_publish": horizon_publish,
        "horizon_settle": horizon_settle,
        "fva_daily": fva_daily,
        "compliance_check": compliance_check,
        "train": train,
        "shadow_score": shadow_score,
        "ingest_doc": ingest,
        "onboarding_step": onboarding,
        "pipeline_step": pipeline,
        "build_snapshot": snapshot,
        "run_forecast": forecast,
        "settle_due": settle_due,
        "analyze_event": analyze,
    }
