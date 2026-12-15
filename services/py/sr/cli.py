"""`uv run sr …` — calendar / schedule utilities, `sr run` (DP 1.16, AC-34), `sr replay` and `sr report` (DP 1.17),
`sr live --dry-run` / `sr worker` / `sr quality` (DP 2.01-2.06). settle / train CLIs follow."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from typing import Any

from sr.calendar import get_calendar, schedule_slots

PHASE1 = ("settle",)


def _model_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--direction-model", default=None, help="model_version_id (default: latest market_logit)")
    p.add_argument("--move-model", default=None, help="model_version_id (default: latest gbdt)")
    p.add_argument(
        "--history-dataset", default=None, help="dataset_version_id for realised windows (default: latest)"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sr", description="baam-stock research services")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calendar", help="XNYS session for a date (UTC)")
    c.add_argument("date", type=date.fromisoformat)
    s = sub.add_parser("schedule", help="expand sched-0.1 slots for a date")
    s.add_argument("date", type=date.fromisoformat)
    s.add_argument(
        "--enqueue",
        default=None,
        help="comma-separated security ids: queue the day's snapshot, prewarm and slot jobs (DP 2.24)",
    )
    dy = sub.add_parser(
        "daily", help="OQ-88: queue the day's daily-shadow jobs (bars, filings, fundamentals, horizon)"
    )
    dy.add_argument("date", nargs="?", default=None, help="session date (default: today in New York)")
    fn = sub.add_parser("finra", help="OQ-102: FINRA daily short-volume files -> local research cache (free)")
    fn.add_argument("action", choices=["sync"])
    fn.add_argument("--from", dest="start", default="2016-01-04")
    fn.add_argument("--to", dest="end", default=None)
    wr = sub.add_parser(
        "weekly-report", help="OQ-101: freshness + horizon scorecard as text; --send mails it"
    )
    wr.add_argument("--send", action="store_true", help="send through the ops notifier (email on the server)")
    wr.add_argument("--as-of", default=None)
    r = sub.add_parser("run", help="one pipeline run: collect -> ... -> schedule settlement (DP 1.16)")
    r.add_argument("--security", required=True, help="comma-separated security ids, e.g. sec_nvda")
    r.add_argument("--targets", default="regular_60m,regular_60m_move")
    r.add_argument("--mode", choices=["replay", "dry_run"], required=True)
    r.add_argument("--as-of", required=True, help="ISO timestamp with timezone, e.g. 2026-12-01T15:00:00Z")
    r.add_argument(
        "--fixture", default=None, help="Parquet 1-second layer; omit to use MARKETDATA_PROVIDER (databento)"
    )
    r.add_argument(
        "--reuse-policy", choices=["reuse_if_unchanged", "force_recompute"], default="reuse_if_unchanged"
    )
    _model_args(r)
    rp = sub.add_parser(
        "replay", help="replay one trading day at the sched-0.1 slots, settle, write the report (DP 1.17)"
    )
    rp.add_argument("--security", required=True)
    rp.add_argument("--date", required=True, type=date.fromisoformat)
    rp.add_argument("--fixture", default=None, help="omit to use MARKETDATA_PROVIDER (databento)")
    rp.add_argument("--out", default=None, help="report directory (default data/replay)")
    _model_args(rp)
    ds = sub.add_parser(
        "dataset", help="build an intraday training dataset version (DP 1.11) from the provider"
    )
    ds.add_argument("--securities", default="sec_nvda,sec_amd,sec_avgo,sec_mu")
    ds.add_argument("--target", default="regular_60m", choices=["regular_60m", "regular_60m_move"])
    ds.add_argument("--from", dest="start", required=True, type=date.fromisoformat)
    ds.add_argument("--to", dest="end", required=True, type=date.fromisoformat)
    ds.add_argument("--fixture", default=None, help="omit to use MARKETDATA_PROVIDER (databento)")
    ds.add_argument("--layer", default="quotes_1s", choices=["quotes_1s", "quotes_1m"],
                    help="databento quote layer: quotes_1m = 1-minute history from 2018 (OQ-84)")  # fmt: skip
    ds.add_argument("--workers", type=int, default=1,
                    help="build in pieces in this many processes (same rows; needs DIRECT_URL / DATABASE_URL)")  # fmt: skip
    ds.add_argument("--as-of", default=None)
    rr = sub.add_parser("report", help="line-by-line verification report of one prediction (Markdown)")
    rr.add_argument("--prediction", required=True)
    nw = sub.add_parser(
        "news", help="ingest Alpaca's free news for the covered tickers (OQ-96; off unless switched on)"
    )
    nw.add_argument("--since", default=None, help="UTC ISO start (default: last stored item - overlap)")
    nw.add_argument(
        "--backfill-titles",
        action="store_true",
        help="fill empty titles of stored news versions from their stored text (contract-1.7, once per row)",
    )
    lv = sub.add_parser("live", help="md-ingest + move scanner over the synthetic feed (DP 2.01-2.03)")
    lv.add_argument("--symbols", default="NVDA,AMD,AVGO,MU")
    lv.add_argument(
        "--dry-run", action="store_true", help="no database: ingest, latency, move hits, planned jobs"
    )
    lv.add_argument("--fixture", default="data/fixtures/nvda_2026-12-01_1s.parquet")
    lv.add_argument("--until", default=None, help="ET wall clock HH:MM to stop at (default: the close)")
    lv.add_argument("--flush-dir", default=None, help="write 1-second parts here (default: none in dry run)")
    lv.add_argument(
        "--provider",
        default=None,
        choices=["alpaca_iex"],
        help="real feed: alpaca_iex = free IEX stream, move alerts only (OQ-95; off unless switched on)",
    )
    lv.add_argument("--targets", default=None, help="tickers to watch (default: marketdata.yaml alpaca.live)")
    wk = sub.add_parser("worker", help="run queued jobs (DP 2.02)")
    wk.add_argument("--once", action="store_true", help="drain the due jobs and exit")
    wk.add_argument("--types", default=None, help="comma-separated job types (default: all with a handler)")
    wk.add_argument(
        "--slots",
        action="store_true",
        help="also run slot forecasts (run_forecast) with the registered models (DP 2.24)",
    )
    _model_args(wk)
    ql = sub.add_parser(
        "quality", help="data-quality report: abstentions and unsettleable by reason (DP 2.06)"
    )
    ql.add_argument("--from", dest="start", required=True, type=date.fromisoformat)
    ql.add_argument("--to", dest="end", required=True, type=date.fromisoformat)
    ql.add_argument("--json", action="store_true")
    mb = sub.add_parser("macro-backfill", help="ALFRED vintages -> macro_releases (DP 2.19)")
    mb.add_argument("--series", required=True, help="comma-separated, e.g. CPIAUCSL,PAYEMS")
    mb.add_argument("--from", dest="start", required=True, type=date.fromisoformat)
    mb.add_argument("--to", dest="end", required=True, type=date.fromisoformat)
    mb.add_argument(
        "--archive",
        default=None,
        help="read captured bodies from this directory (default: live, FRED_API_KEY)",
    )
    dk = sub.add_parser("dockets", help="poll the configured court dockets once (DP 2.20)")
    dk.add_argument(
        "--archive", default=None, help="read captured bodies from this directory (default: live)"
    )
    tr = sub.add_parser("train", help="train one model on a dataset version (DP 1.12 / 3.02-3.03)")
    tr.add_argument("--dataset", required=True)
    tr.add_argument("--recipe", default="market_logit",
                    choices=["market_logit", "market_event_logit", "gbdt_direction", "market_sector", "market_sector_company",
                             "event_typed_logit", "gbdt_typed", "volume_logit", "gbdt_volume"])  # fmt: skip
    tr.add_argument("--filings", action="store_true",
                    help="event features from the SEC filing calendar (sr filings sync) instead of DB events (OQ-86)")  # fmt: skip
    tr.add_argument("--seed", type=int, default=None)
    ev = sub.add_parser(
        "evaluate", help="candidate vs comparator: holdout + settled shadow, gate (DP 3.04-3.06)"
    )
    ev.add_argument("--candidate", required=True)
    ev.add_argument("--comparator", required=True)
    ev.add_argument("--dataset", default=None, help="dataset version whose holdout rows to include")
    ev.add_argument(
        "--as-of", default=None, help="ISO timestamp; shadow forecasts settled by then (default: now)"
    )
    ev.add_argument("--no-shadow", action="store_true")
    ev.add_argument(
        "--filings", action="store_true", help="event features from the SEC filing calendar (OQ-86)"
    )
    fl = sub.add_parser("filings", help="SEC filing calendar for event timing features (OQ-86; free, public)")
    fl.add_argument("action", choices=["sync", "show"])
    fl.add_argument("--tickers", default=None, help="default: pilots + basket peers + TSM, MRVL")
    dd = sub.add_parser("dataset-diff", help="compare two dataset versions row by row (DP 3.01)")
    dd.add_argument("base")
    dd.add_argument("new")
    md = sub.add_parser(
        "model", help="model lifecycle as a named person (DP 3.06); the page uses the same checks"
    )
    md.add_argument("action", choices=["shadow", "submit", "approve", "reject", "rollback"])
    md.add_argument("id", help="model_version_id (deployment_id for rollback)")
    md.add_argument("--actor", required=True, help="who does it (recorded in model_review_events)")
    md.add_argument("--role", required=True, choices=["researcher", "reviewer", "admin"])
    md.add_argument("--evaluation", default=None, help="evaluation_id (submit)")
    md.add_argument("--note", default=None, help="approval note / reason (approve, reject, rollback)")
    md.add_argument("--audience", default="internal", help="approve: visibility level (D-33)")
    md.add_argument("--slices", default=None, help="approve: comma-separated passing slices (sliced targets)")
    au = sub.add_parser("audience", help="assess which visibility level a model passed (DP 3.10, D-33)")
    au.add_argument("model")
    au.add_argument(
        "--dataset", default=None, help="dataset version for the holdout (default: the model's own)"
    )
    au.add_argument("--as-of", default=None)
    rc = sub.add_parser(
        "recalibrate", help="new calibration_version of a direction model, into shadow only (DP 3.12)"
    )
    rc.add_argument("model")
    rc.add_argument("--as-of", default=None)
    bo = sub.add_parser(
        "back-office", help="review queue, drift checks and FVA reports once (DP 3.11-3.12, 3.15)"
    )
    bo.add_argument("--as-of", default=None)
    cp = sub.add_parser("compliance", help="restricted content and display-licence checks once (DP 3.13)")
    cp.add_argument("--as-of", default=None)
    hz = sub.add_parser(
        "horizon", help="mid-horizon research and runs (DP 5.02-5.08; publishing needs horizon.enabled)"
    )
    hz.add_argument(
        "action",
        choices=[
            "dataset",
            "train",
            "evaluate",
            "publish",
            "settle",
            "fundamentals",
            "dividends",
            "vix",
            "bars",
            "scorecard",
        ],
    )
    hz.add_argument("--target", default="close_5d", choices=["close_1d", "close_5d", "close_20d"])
    hz.add_argument("--securities", default="sec_nvda,sec_amd,sec_avgo,sec_mu")
    hz.add_argument("--from", dest="start", default="2016-01-04")
    hz.add_argument("--to", dest="end", default=None)
    hz.add_argument("--dataset", default=None)
    hz.add_argument("--model", default=None)
    hz.add_argument("--comparator", default=None)
    hz.add_argument("--date", default=None, help="publish: session date")
    hz.add_argument("--as-of", default=None)
    hz.add_argument(
        "--move-model",
        action="store_true",
        help="train: also fit the mv-0.1 move-size model (OQ-100; shadow only)",
    )
    hz.add_argument(
        "--flat-from-range",
        action="store_true",
        help="train: fr-0.1, P(flat) from the move-size model (OQ-114; implies --move-model; shadow only)",
    )
    hz.add_argument(
        "--filings", action="store_true", help="dataset: add hz-0.2 earnings columns from the filing calendar"
    )
    hz.add_argument(
        "--features",
        default=None,
        help="train: feature set (hz-0.1 default, hz-0.2 = + earnings, OQ-87; hz-0.3 = + VIX)",
    )
    hz.add_argument(
        "--vix", action="store_true", help="dataset: add the hz-0.3 VIX columns (sec_vix bars, OQ-89)"
    )
    hz.add_argument(
        "--backfill",
        action="store_true",
        help="vix: load the history from --from (available from the next open)",
    )
    sg = sub.add_parser(
        "signals", help="Phase 6 signals: define / backtest / paper (DP 6.02-6.08; paper needs paper_enabled)"
    )
    sg.add_argument(
        "action", choices=["define-example", "backtest", "start-paper", "paper", "submit", "approve"]
    )
    sg.add_argument("--definition", default=None)
    sg.add_argument("--models", default=None, help="define-example: comma-separated pinned model ids")
    sg.add_argument("--securities", default="sec_nvda,sec_amd,sec_avgo,sec_mu")
    sg.add_argument("--from", dest="start", default="2016-01-04")
    sg.add_argument("--to", dest="end", default=None)
    sg.add_argument("--backtest", default=None)
    sg.add_argument("--date", default=None)
    sg.add_argument("--actor", default=None)
    sg.add_argument("--note", default=None)
    sg.add_argument("--as-of", default=None)
    dbn = sub.add_parser(
        "databento",
        help="D-13 Databento: estimate / fetch (spends, needs --yes) / build cache / load daily bars",
    )
    dbn.add_argument("action", choices=["estimate", "fetch", "build", "load-daily", "splits", "volume"])
    dbn.add_argument("--kinds", default="quotes,status", help="estimate/fetch: quotes,status,closes,daily")
    dbn.add_argument("--symbols", default=None, help="default: the 17-symbol universe")
    dbn.add_argument("--from", dest="start", default=None)
    dbn.add_argument("--to", dest="end", default=None)
    dbn.add_argument("--max-usd", type=float, default=None, help="fetch: refuse above this estimate")
    dbn.add_argument("--yes", action="store_true", help="fetch: a person approved the estimate")
    dbn.add_argument("--force", action="store_true", help="build: rebuild sessions already in the cache")
    for name in PHASE1:
        sub.add_parser(name, help="Phase 1 (not implemented yet)")
    a = ap.parse_args(argv)
    if a.cmd in ("train", "evaluate", "dataset-diff", "model"):
        return cmd_training(a)
    if a.cmd in ("audience", "recalibrate", "back-office", "compliance"):
        return cmd_back_office(a)
    if a.cmd == "horizon":
        return cmd_horizon(a)
    if a.cmd == "filings":
        return cmd_filings(a)
    if a.cmd == "databento":
        return cmd_databento(a)
    if a.cmd == "dataset":
        return cmd_dataset(a)
    if a.cmd == "signals":
        return cmd_signals(a)
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "replay":
        return cmd_replay(a)
    if a.cmd == "report":
        return cmd_report(a)
    if a.cmd == "news":
        return cmd_news(a)
    if a.cmd == "live":
        return cmd_live(a)
    if a.cmd == "worker":
        return cmd_worker(a)
    if a.cmd == "quality":
        return cmd_quality(a)
    if a.cmd == "macro-backfill":
        return cmd_macro_backfill(a)
    if a.cmd == "dockets":
        return cmd_dockets(a)
    if a.cmd == "calendar":
        x = get_calendar().session(a.date)
        print(
            json.dumps(
                {
                    "session_date": str(x.session_date),
                    "status": x.status,
                    "open_at": x.open_at.isoformat() if x.open_at else None,
                    "close_at": x.close_at.isoformat() if x.close_at else None,
                    "calendar_version": x.calendar_version,
                    "source": x.source,
                },
                indent=2,
            )
        )
        return 0
    if a.cmd == "daily":
        from datetime import UTC as _UTC
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo

        from sr.db import connect
        from sr.jobs.scheduler import enqueue_daily

        day = (
            date.fromisoformat(a.date)
            if a.date
            else _dt.now(_UTC).astimezone(ZoneInfo("America/New_York")).date()
        )
        from sr.ops.notify import get_notifier
        from sr.ops.weekly import check_freshness

        conn = connect(autocommit=True)
        try:
            made = enqueue_daily(conn, day)
            stale = (
                []
                if a.date
                else [r["ref"] for r in check_freshness(conn, _dt.now(_UTC), get_notifier()) if not r["ok"]]
            )
        finally:
            conn.close()
        print(json.dumps({"session_date": day.isoformat(), "queued": sum(1 for _, m in made if m),
                          "existing": sum(1 for _, m in made if not m), "stale": stale}))  # fmt: skip
        return 0
    if a.cmd == "finra":
        from datetime import UTC as _UTC
        from datetime import datetime as _dt

        from sr.marketdata.providers.finra import sync

        end = date.fromisoformat(a.end) if a.end else _dt.now(_UTC).date()
        print(json.dumps(sync(date.fromisoformat(a.start), end)))
        return 0
    if a.cmd == "weekly-report":
        from datetime import UTC as _UTC
        from datetime import datetime as _dt

        from sr.db import connect
        from sr.ops.notify import get_notifier
        from sr.ops.weekly import send_weekly, weekly_report

        at = _dt.fromisoformat(a.as_of) if a.as_of else _dt.now(_UTC)
        conn = connect(autocommit=True)
        try:
            if a.send:
                ok = send_weekly(conn, at, get_notifier())
                print(json.dumps({"sent": ok}))
                return 0 if ok else 1
            print(weekly_report(conn, at))
        finally:
            conn.close()
        return 0
    if a.cmd == "schedule" and a.enqueue:
        from sr.db import connect
        from sr.jobs.scheduler import enqueue_back_office, enqueue_session, enqueue_shadow_score
        from sr.onboarding.shadow_stage import onboarding_shadow_securities

        conn = connect(autocommit=True)
        try:
            secs = a.enqueue.split(",")
            secs += [
                s for s in onboarding_shadow_securities(conn) if s not in secs
            ]  # DP 3.08: internal live line
            print(json.dumps(enqueue_session(conn, a.date, secs, slots=True)))
            enqueue_shadow_score(conn, a.date)  # DP 3.05: score shadow models after the close
            enqueue_back_office(conn, a.date)  # DP 3.11-3.13, 3.15: review queue, drift, report, compliance
        finally:
            conn.close()
        return 0
    if a.cmd == "schedule":
        for sl in schedule_slots(a.date):
            print(
                f"{sl.slot_id:<15} {sl.time_et} ET  {sl.scheduled_for.isoformat()}  {sl.status:<13} {','.join(sl.target_ids)}"
            )
        return 0
    print(f"`sr {a.cmd}` is a Phase 1 command and is not implemented yet.", file=sys.stderr)
    return 2


def _models_and_history(conn: Any, a: argparse.Namespace) -> tuple[Any, Any]:
    import pandas as pd

    from sr.forecast.run import load_models
    from sr.train.train import load_dataset

    def latest(family: str) -> str:
        row = conn.execute(
            "select model_version_id from model_versions where model_family = %s order by model_version_id desc limit 1",
            (family,),
        ).fetchone()
        if row is None:
            raise SystemExit(f"no {family} model registered; train one first (DP 1.12 / 1.13)")
        return str(row["model_version_id"])

    from sr.train.deploy import deployed_model

    # the approved (active) deployment when there is one, else the newest registered model (internal tier)
    models = load_models(
        conn,
        a.direction_model or deployed_model(conn, "regular_60m") or latest("market_logit"),
        a.move_model or deployed_model(conn, "regular_60m_move") or latest("gbdt"),
    )
    ds_id = a.history_dataset
    if ds_id is None:
        row = conn.execute(
            "select dataset_version_id from training_dataset_versions where target_id = 'regular_60m' order by created_at desc limit 1"
        ).fetchone()
        ds_id = row["dataset_version_id"] if row else None
    history = (
        load_dataset(conn, ds_id)[1]
        if ds_id
        else pd.DataFrame(columns=["security_id", "session_date", "t0_ts", "end_ts", "relative_return_pp"])
    )
    return models, history


def _provider(fixture: str | None, as_of: Any = None, layer: str = "quotes_1s") -> Any:
    """--fixture PATH, else MARKETDATA_PROVIDER (fixture needs a path; databento reads the local cache)."""
    if fixture:
        if layer != "quotes_1s":
            raise ValueError("--layer needs the databento provider, not a fixture")
        from sr.marketdata.providers.fixture import FixtureProvider

        return FixtureProvider(fixture, as_of=as_of)
    from sr.marketdata.providers.databento import provider

    return provider(as_of=as_of, layer=layer)


def cmd_dataset(a: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from sr.db import connect
    from sr.train.dataset import build_dataset

    at = datetime.fromisoformat(a.as_of.replace("Z", "+00:00")) if a.as_of else datetime.now(UTC)
    conn = connect(autocommit=True)
    try:
        secs = a.securities.split(",")
        rows = None
        if a.workers > 1:
            import functools
            import os

            from sr.train.dataset import build_rows_chunked

            if a.fixture:
                raise ValueError("--workers needs the databento provider")
            from sr.marketdata.providers.databento import provider as _p

            rows = build_rows_chunked(functools.partial(_p, layer=a.layer), secs, a.start, a.end, a.target, at,
                                      db_url=os.environ.get("DIRECT_URL") or os.environ.get("DATABASE_URL"),
                                      workers=a.workers)  # fmt: skip
        r = build_dataset(
            conn, _provider(a.fixture, layer=a.layer), secs, a.start, a.end, a.target, at, rows=rows
        )
    finally:
        conn.close()
    print(json.dumps({k: v for k, v in vars(r).items() if k != "frame"}, indent=2, default=str))
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    from datetime import datetime

    from sr.db import connect
    from sr.pipeline.orchestrator import RunContext, run_pipeline

    as_of = datetime.fromisoformat(a.as_of.replace("Z", "+00:00"))
    conn = connect()
    try:
        models, history = _models_and_history(conn, a)
        ctx = RunContext(_provider(a.fixture, as_of), models, history)
        res = run_pipeline(
            conn, a.security.split(","), a.targets.split(","), a.mode, as_of, ctx, reuse_policy=a.reuse_policy
        )
        conn.commit()
    finally:
        conn.close()
    print(
        json.dumps(
            {
                "pipeline_run_id": res.pipeline_run_id,
                "status": res.status,
                "outputs": res.outputs,
                "steps": [(s["step_no"], s["step"], s["status"]) for s in res.steps],
            },
            indent=2,
            default=str,
        )
    )
    return 0 if res.status in ("succeeded", "partial") else 1


def cmd_replay(a: argparse.Namespace) -> int:
    from pathlib import Path

    from sr.db import connect
    from sr.pipeline.orchestrator import RunContext
    from sr.replay.runner import replay_day

    conn = connect()
    try:
        models, history = _models_and_history(conn, a)
        res = replay_day(
            conn,
            a.security,
            a.date,
            lambda t: RunContext(_provider(a.fixture, t), models, history),
            lambda t: _provider(a.fixture, t),
            out_dir=Path(a.out) if a.out else None,
        )
        conn.commit()
    finally:
        conn.close()
    fails = sum(c["result"] == "FAIL" for r in res.reports for c in r["checks"])
    print(
        json.dumps(
            {
                "pipeline_runs": res.pipeline_run_ids,
                "predictions": len(res.reports),
                "check_failures": fails,
                "markdown": str(res.markdown_path),
                "html": str(res.html_path),
            },
            indent=2,
        )
    )
    return 0 if fails == 0 else 1


def cmd_report(a: argparse.Namespace) -> int:
    from sr.db import connect
    from sr.replay.report import prediction_report, to_markdown

    conn = connect()
    try:
        print(to_markdown(prediction_report(conn, a.prediction)))
    finally:
        conn.close()
    return 0


def cmd_live(a: argparse.Namespace) -> int:
    from datetime import datetime, time, timedelta
    from pathlib import Path

    import pandas as pd

    from sr.calendar.calendar import et_to_utc
    from sr.config import load
    from sr.jobs.handlers import live_snapshot_quotes
    from sr.marketdata.live import LiveIngest, LiveQuoteStore, SimulatedFeed, advance
    from sr.snapshot.builder import schedule
    from sr.snapshot.triggers import MoveScanner

    if a.provider == "alpaca_iex":
        return _live_alpaca(a)
    if not a.dry_run:
        print(
            "live ingest needs the D-13 vendor adapter; only --dry-run on the synthetic feed exists",
            file=sys.stderr,
        )
        return 2
    raw = pd.read_parquet(a.fixture)
    day = raw["ts"].min().tz_convert("America/New_York").date()
    syms = [x.strip() for x in a.symbols.split(",") if x.strip()]
    peers = list(load("benchmarks")["semis_peer_v1"]["constituents"])
    mapping = dict(raw[["symbol", "security_id"]].drop_duplicates().itertuples(index=False, name=None))
    want = {k: v for k, v in mapping.items() if k in set(syms) | set(peers)}
    missing = [x for x in syms if x not in mapping]
    if missing:
        print(f"symbols not in the fixture: {missing}", file=sys.stderr)
        return 2
    s = get_calendar().session(day)
    assert s.open_at is not None and s.close_at is not None
    if a.until:
        hh, mm = (int(x) for x in a.until.split(":"))
        end = et_to_utc(day, time(hh, mm))
    else:
        end = s.close_at
    now = {"t": s.open_at - timedelta(minutes=21)}
    store = LiveQuoteStore(lambda: now["t"], "src_fixture_synthetic", synthetic=True)
    ing = LiveIngest(store, want, flush_dir=Path(a.flush_dir) if a.flush_dir else None)
    feed = SimulatedFeed(raw, want)
    scan = MoveScanner()
    every = timedelta(seconds=float(load("market_move_rules")["scan_every_s"]))
    hits: list[dict[str, Any]] = []
    t: datetime = now["t"]
    nxt = s.open_at
    while t <= end:
        now["t"] = t
        advance(feed, ing, t)
        if s.open_at <= t < s.close_at and t >= nxt:
            ids = sorted(want.values())
            q = live_snapshot_quotes(store, ids, t)
            for sym in syms:
                sec = mapping[sym]
                w = {mapping[p]: 1.0 for p in peers if p != sym}
                w = {k: 1.0 / len(w) for k in w}
                for c in scan.scan(q, sec, t, weights=w):
                    hits.append(
                        {"symbol": sym, "rule_id": c.rule_id, "at": t.isoformat(), "move": c.move_pct}
                    )
            nxt = t + every
        if ing.flush_dir is not None and int(t.timestamp()) % int(load("live")["flush_every_s"]) == 0:
            ing.flush()
        t += timedelta(seconds=5)
    ing.flush()
    trig = [x for x in schedule(s) if x.analysis_as_of <= end]
    out = {
        "synthetic": True,
        "session_date": day.isoformat(),
        "symbols": syms,
        "rows_1s": len(store.frame()),
        "metrics": ing.metrics(now["t"]),
        "move_hits": hits,
        "planned_snapshot_jobs": len(trig) * len(syms),
        "parts": [str(p) for p in ing.parts],
    }
    print(json.dumps(out, indent=2, default=str))
    return 0


def cmd_news(a: argparse.Namespace) -> int:
    """OQ-96: one poll of Alpaca's free news -> evidence ingest (dedupe on content; edits become corrections)."""
    from datetime import UTC, datetime, timedelta

    from sr.config import load
    from sr.db import connect
    from sr.evidence.ingest import ingest
    from sr.evidence.sources.alpaca_news import AlpacaNewsSource, cfg, enabled

    if a.backfill_titles:
        from sr.evidence.sources.alpaca_news import backfill_titles

        conn = connect(autocommit=True)
        try:
            print(json.dumps({"titles_filled": backfill_titles(conn)}))
        finally:
            conn.close()
        return 0
    if not enabled():
        print("Alpaca news is off (live_evidence.yaml alpaca_news.enabled / SR_ALPACA_NEWS)", file=sys.stderr)
        return 2
    src = AlpacaNewsSource()
    conn = connect(autocommit=True)
    try:
        if a.since:
            since = datetime.fromisoformat(a.since.replace("Z", "+00:00"))
        else:
            row = conn.execute(
                """select max(v.source_published_at) as t from source_document_versions v
                    join source_documents d using (doc_id) where d.source_id = %s""",
                (src.source_id,),
            ).fetchone()
            now = datetime.now(UTC)
            last = row["t"] if row else None
            since = (
                last - timedelta(seconds=float(load("live_evidence")["overlap_s"]))
                if last
                else now - timedelta(minutes=int(cfg()["first_lookback_min"]))
            )
        docs = src.poll(since)
        done = datetime.now(UTC)
        res = [ingest(conn, d, done) for d in docs]
    finally:
        conn.close()
    counts: dict[str, int] = {}
    for r in res:
        counts[r.status] = counts.get(r.status, 0) + 1
    print(json.dumps({"since": since.isoformat(), "fetched": len(docs), **counts}))
    return 0


def _live_alpaca(a: argparse.Namespace) -> int:
    """OQ-95: watch today's regular session on the free IEX stream; alerts through the ops notifier."""
    import asyncio
    import logging
    from datetime import UTC, datetime, time, timedelta
    from pathlib import Path
    from zoneinfo import ZoneInfo

    from sr.calendar.calendar import et_to_utc
    from sr.config import load, repo_root
    from sr.marketdata.move_watch import MoveWatch, run_session
    from sr.marketdata.providers.alpaca_live import AlpacaIexStream, cfg, enabled
    from sr.ops.notify import get_notifier

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not enabled():
        print(
            "Alpaca live stream is off (marketdata.yaml alpaca.live.enabled / SR_ALPACA_LIVE)",
            file=sys.stderr,
        )
        return 2
    c = cfg()
    now = datetime.now(UTC)
    day = now.astimezone(ZoneInfo("America/New_York")).date()
    s = get_calendar().session(day)
    if s.open_at is None or s.close_at is None or now >= s.close_at:
        print(json.dumps({"session_date": day.isoformat(), "status": "no_regular_session_left"}))
        return 0
    end = s.close_at
    if a.until:
        hh, mm = (int(x) for x in a.until.split(":"))
        end = min(end, et_to_utc(day, time(hh, mm)))
    start = s.open_at - timedelta(minutes=int(c["start_before_open_min"]))
    targets = [x.strip().upper() for x in (a.targets or ",".join(c["targets"])).split(",") if x.strip()]
    out = repo_root() / Path(str(c["out_dir"]))
    watch = MoveWatch(targets, lambda: datetime.now(UTC), notifier=get_notifier(), out_dir=out)
    from sr.evidence.sources import alpaca_news

    if alpaca_news.enabled():  # OQ-96: alert mails list the ticker's recent headlines
        nc = alpaca_news.cfg()
        news = alpaca_news.AlpacaNewsSource()
        watch.headlines = lambda tk, at: news.headlines(tk, at, int(nc["alert_lookback_min"]))[
            : int(nc["alert_max_headlines"])
        ]

    async def go() -> None:
        wait = (start - datetime.now(UTC)).total_seconds()
        if wait > 0:
            await asyncio.sleep(wait)
        await run_session(
            watch, AlpacaIexStream(status_symbols=watch.targets), end, lambda: datetime.now(UTC),
            float(load("market_move_rules")["scan_every_s"]),
        )  # fmt: skip

    asyncio.run(go())
    print(
        json.dumps({"session_date": day.isoformat(), "symbols": watch.symbols, "hits": watch.hits}, indent=2)
    )
    return 0


def cmd_worker(a: argparse.Namespace) -> int:
    from pathlib import Path

    from sr.config import load, repo_root
    from sr.db import connect
    from sr.jobs.handlers import LiveContext, make_handlers
    from sr.jobs.worker import Worker, system_clock
    from sr.marketdata.live import ParquetQuoteStore

    conn = connect(autocommit=True)
    try:
        store = ParquetQuoteStore(repo_root() / Path(str(load("live")["flush_dir"])), system_clock)
        run_context = None
        if (
            a.slots
        ):  # DP 2.24: slot forecasts read the 1-second layer through the store, models from the registry
            from sr.pipeline.orchestrator import RunContext

            models, history = _models_and_history(conn, a)

            def run_context(at: Any, lag: Any) -> Any:
                return RunContext(store, models, history, publish_lag=lag)

        handlers = make_handlers(LiveContext(store, {}, system_clock, run_context=run_context))
        if run_context is None:
            handlers.pop("run_forecast")  # without --slots: slot jobs wait for a worker that has the models
        if a.types:
            keep = set(a.types.split(","))
            handlers = {k: v for k, v in handlers.items() if k in keep}
        w = Worker(conn, handlers)
        if a.once:
            recs = w.drain()
            print(json.dumps([r.__dict__ for r in recs], indent=2, default=str))
            return 0 if all(r.status == "succeeded" for r in recs) else 1
        w.run_forever()
    finally:
        conn.close()
    return 0


def cmd_quality(a: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from sr.db import connect
    from sr.eval.quality_report import quality_report, to_markdown

    conn = connect()
    try:
        rep = quality_report(conn, a.start, a.end, datetime.now(UTC))
    finally:
        conn.close()
    print(json.dumps(rep, indent=2, default=str) if a.json else to_markdown(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def _transport(archive: str | None, user_agent_env: str | None, rate: float) -> Any:
    from sr.evidence.sources.transport import ArchiveTransport, LiveTransport

    if archive:
        return ArchiveTransport(archive)
    return LiveTransport(user_agent_env, rate, user_agent="baam-stock-research/0.1")


def cmd_macro_backfill(a: argparse.Namespace) -> int:
    from sr.config import load
    from sr.db import connect
    from sr.evidence.sources.alfred import AlfredSource
    from sr.macro.releases import backfill

    src = AlfredSource(
        _transport(a.archive, None, float(load("macro")["max_requests_per_s"])), archive=bool(a.archive)
    )
    conn = connect()
    try:
        res = backfill(conn, src, a.series.split(","), a.start, a.end)
    finally:
        conn.close()
    for s, r in res.items():
        print(f"{s}: inserted {r.inserted}, existing {r.existing}, first releases {r.first_releases}")
    return 0


def _filing_times(a: argparse.Namespace) -> Any:
    """--filings: the stored SEC filing calendar as event times (OQ-86); else None (DB events)."""
    if not getattr(a, "filings", False):
        return None
    import pandas as pd

    from sr.evidence.filings import calendar_path, event_times_from_calendar

    p = calendar_path()
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run `sr filings sync` first")
    return event_times_from_calendar(pd.read_parquet(p))


def cmd_filings(a: argparse.Namespace) -> int:
    """sr filings sync|show (OQ-86): EDGAR submissions metadata -> data/sec/filing_calendar.parquet. Free."""
    import pandas as pd

    from sr.evidence.filings import calendar_path, sync_calendar

    p = calendar_path()
    if a.action == "sync":
        sync_calendar(a.tickers.split(",") if a.tickers else None)
    f = pd.read_parquet(p)
    counts = f.groupby(["ticker", "category"]).size().unstack(fill_value=0)
    print(json.dumps({"path": str(p), "rows": len(f), "from": str(f["accepted_at"].min()),
                      "to": str(f["accepted_at"].max()), "by_ticker": counts.to_dict(orient="index")},
                     indent=2, default=str))  # fmt: skip
    return 0


def cmd_training(a: argparse.Namespace) -> int:
    """sr train / evaluate / dataset-diff / model (DP 3.01-3.06). Prints JSON."""
    from datetime import UTC, datetime

    from sr.db import connect

    conn = connect(autocommit=True)
    try:
        if a.cmd == "train":
            from sr.train.train import run_training

            r = run_training(conn, a.dataset, seed=a.seed, recipe=a.recipe, event_times=_filing_times(a))
            out: dict[str, Any] = {"training_run_id": r.training_run_id, "status": r.status, "reused": r.reused,
                                   "model_version_id": r.artifact_paths.get("model_version_id")}  # fmt: skip
        elif a.cmd == "evaluate":
            from sr.eval.evaluation import evaluate_candidate

            at = datetime.fromisoformat(a.as_of) if a.as_of else datetime.now(UTC)
            e = evaluate_candidate(
                conn, a.candidate, a.comparator, a.dataset, at, include_shadow=not a.no_shadow,
                event_times=_filing_times(a),
            )  # fmt: skip
            out = {"evaluation_id": e.evaluation_id, "eval_subset": e.comparison.eval_subset,
                   "common_coverage": e.comparison.common_coverage, "gate_result": e.gate.result,
                   "failed_conditions": e.gate.failed_conditions}  # fmt: skip
        elif a.cmd == "dataset-diff":
            from sr.train.dataset_diff import diff_datasets

            d = diff_datasets(conn, a.base, a.new)
            out = {"diff_id": d.diff_id, "counts": d.counts, "by_reason": d.by_reason, "split_changes": d.split_changes,
                   "reused": d.reused}  # fmt: skip
        else:
            from sr.train import deploy

            result: str | None
            if a.action == "shadow":
                result = deploy.enter_shadow(conn, a.id, a.actor, a.role, a.note)
            elif a.action == "submit":
                result = deploy.submit(conn, a.id, a.evaluation, a.actor, a.role, a.note)
            elif a.action == "approve":
                result = deploy.approve(conn, a.id, a.actor, a.note or "", a.role, a.audience,
                                        a.slices.split(",") if a.slices else None)  # fmt: skip
            elif a.action == "reject":
                result = deploy.reject(conn, a.id, a.actor, a.note or "", a.role)
            else:
                result = deploy.rollback(conn, a.id, a.actor, a.note or "", a.role)
            out = {"action": a.action, "result": result}
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        conn.close()


def cmd_back_office(a: argparse.Namespace) -> int:
    """sr audience / recalibrate / back-office / compliance (DP 3.10-3.13, 3.15). Prints JSON. Nothing here
    deploys or opens a visibility level: assessments and candidates wait for a reviewer."""
    from datetime import UTC, datetime

    from sr.db import connect

    at = datetime.fromisoformat(a.as_of) if a.as_of else datetime.now(UTC)
    conn = connect(autocommit=True)
    try:
        out: dict[str, Any]
        if a.cmd == "audience":
            from sr.eval.audience import assess

            r = assess(conn, a.model, at, a.dataset)
            out = {"assessment_id": r.assessment_id, "eligible_audience": r.eligible_audience,
                   "passing_slices": r.passing_slices, "failed_conditions": r.failed_conditions}  # fmt: skip
        elif a.cmd == "recalibrate":
            from sr.train.recalibrate import recalibrate

            rr = recalibrate(conn, a.model, at, trigger="manual", requested_by="cli")
            out = {"status": rr.status, "model_version_id": rr.model_version_id,
                   "calibration_version": rr.calibration_version, "n_rows": rr.n_rows, "groups": rr.groups}  # fmt: skip
        elif a.cmd == "back-office":
            from sr.eval.drift import check_drift
            from sr.eval.residuals import build_report
            from sr.eval.review_queue import build_queue

            out = {"review_items": build_queue(conn, at)}
            for target in ("regular_60m", "regular_60m_move"):
                d = check_drift(conn, target, at)
                out[target] = {"drift": d.result, "diff": d.diff, "ci95": d.ci95,
                               "recalibration": d.recalibration_model_version_id,
                               "report_id": build_report(conn, target, at)[0]}  # fmt: skip
        else:
            from sr.ops.compliance import run_checks

            c = run_checks(conn, at)
            out = {"compliance_run_id": c.compliance_run_id, "status": c.status, "checks": c.checks}
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        conn.close()


UNIVERSE = "NVDA,AMD,AVGO,MU,TSM,MRVL,INTC,QCOM,TXN,ADI,AMAT,LRCX,KLAC,SOXX,SMH,QQQ,SPY"


def cmd_databento(a: argparse.Namespace) -> int:
    """sr databento (D-13, OQ-78). estimate is free; fetch spends credits and needs --max-usd and --yes after a person
    approved the estimate; build converts downloaded files; load-daily appends daily_bars; splits lists candidates."""
    import json as _json
    from datetime import date as _date

    from sr.marketdata.providers import databento as dbx

    syms = (a.symbols or UNIVERSE).split(",")
    if a.action in ("estimate", "fetch"):
        if not (a.start and a.end):
            print("--from and --to are required", file=sys.stderr)
            return 2
        import databento as db

        reqs = [
            r
            for k in a.kinds.split(",")
            for r in dbx.plan(k, syms, _date.fromisoformat(a.start), _date.fromisoformat(a.end))
        ]
        client = db.Historical(dbx.api_key())
        if a.action == "estimate":
            est = dbx.estimate(client, reqs)
            print(_json.dumps({"total_usd": round(sum(e["usd"] for e in est), 4), "requests": est}, indent=2))
            return 0
        cap = a.max_usd if a.max_usd is not None else float(dbx.cfg()["fetch"]["default_max_usd"])
        out = dbx.fetch(client, reqs, cap, a.yes)
        print(_json.dumps(out, indent=2, default=str))
        return 1 if "refused" in out else 0
    if a.action == "build":
        print(_json.dumps(dbx.build_cache(force=a.force), indent=2))
        return 0
    if a.action == "volume":  # OQ-93: owned ohlcv-1m files -> cache/volume_1m.parquet (local, free)
        from sr.marketdata.volume_1m import build_volume_cache

        print(_json.dumps(build_volume_cache(force=a.force), indent=2, default=str))
        return 0
    if a.action == "splits":
        import pandas as pd

        cl = pd.read_parquet(dbx.cache_dir() / "cache" / "closes.parquet")
        print(_json.dumps(dbx.split_candidates(cl), indent=2, default=str))
        return 0
    from sr.db import connect
    from sr.horizon.bars import ingest_bars

    src = dbx.DatabentoDailyBars()
    sids = [dbx.sid_of(s) for s in syms]
    f = src.frame[src.frame["security_id"].isin(sids)]
    conn = connect(autocommit=True)
    try:
        counts = ingest_bars(conn, f, src.source_id)
    finally:
        conn.close()
    print(
        _json.dumps(
            {"counts": counts, "refused_unconfirmed_splits": src.refused, "missing_closes": src.missing},
            indent=2,
            default=str,
        )
    )
    return 0


def cmd_horizon(a: argparse.Namespace) -> int:
    """sr horizon dataset / train / evaluate / publish / settle (DP 5.05-5.08). Prints JSON. `publish` refuses while
    config/horizon.yaml enabled is false; nothing here deploys a model or turns the flag on."""
    from datetime import UTC, date, datetime

    from sr.config import load
    from sr.db import connect

    at = datetime.fromisoformat(a.as_of) if a.as_of else datetime.now(UTC)
    if a.action == "publish" and not load("horizon")["enabled"]:  # refuse before touching anything
        print(
            "horizon.enabled is false: publishing is off (turned on by a person in config/horizon.yaml)",
            file=sys.stderr,
        )
        return 2
    conn = connect(autocommit=True)
    try:
        out: dict[str, Any]
        if a.action == "dataset":
            from sr.horizon.dataset import build_dataset

            end = date.fromisoformat(a.end) if a.end else at.date()
            d = build_dataset(conn, a.securities.split(","), a.target, date.fromisoformat(a.start), end, at,
                              earnings_times=_filing_times(a), with_vix=a.vix)  # fmt: skip
            out = {"dataset_version_id": d.dataset_version_id, "n_rows": d.row["n_rows"], "splits": d.row["splits"],
                   "exclusions": d.row["exclusions"]}  # fmt: skip
        elif (
            a.action == "fundamentals"
        ):  # SEC XBRL companyfacts -> fundamental_snapshots (free, public; append-only)
            from sr.horizon.fundamentals import sync_fundamentals

            out = sync_fundamentals(conn, a.securities.split(","))
        elif a.action == "bars":  # Alpaca free SIP daily history for securities added later (OQ-92)
            from sr.marketdata.providers.alpaca import AlpacaDailyBars, backfill_daily_bars

            end = date.fromisoformat(a.end) if a.end else at.date()
            out = backfill_daily_bars(
                conn, AlpacaDailyBars(), a.securities.split(","), date.fromisoformat(a.start), end
            )
        elif a.action == "dividends":  # Alpaca free corporate actions -> dividend_cash on stored bars (OQ-89)
            from sr.marketdata.providers.alpaca import AlpacaDailyBars, apply_dividends

            syms = [f"sec_{x.lower()}" for x in load("jobs")["daily_data"]["bar_symbols"]]
            end = date.fromisoformat(a.end) if a.end else at.date()
            out = apply_dividends(conn, AlpacaDailyBars(), syms, date.fromisoformat(a.start), end)
        elif a.action == "vix":  # Cboe free VIX history -> sec_vix daily bars (OQ-89)
            from sr.marketdata.providers.cboe import VixDaily, update_vix

            end = date.fromisoformat(a.end) if a.end else at.date()
            out = update_vix(conn, VixDaily(), end, date.fromisoformat(a.start) if a.backfill else None)
        elif a.action == "train":
            from sr.horizon.train import train

            t = train(
                conn,
                a.dataset,
                feature_set=a.features,
                move_model=a.move_model or a.flat_from_range,
                flat_from_range=a.flat_from_range,
            )
            out = {
                "training_run_id": t.training_run_id,
                "model_version_id": t.model_version_id,
                "reused": t.reused,
            }
        elif a.action == "evaluate":
            from sr.horizon.evaluate import evaluate

            e = evaluate(conn, a.model, a.comparator, a.dataset, at)
            out = {
                "evaluation_id": e.evaluation_id,
                "gate_result": e.gate.result,
                "failed_conditions": e.gate.failed_conditions,
            }
        elif a.action == "publish":
            if not load("horizon")["enabled"]:
                print(
                    "horizon.enabled is false: publishing is off (turned on by a person in config/horizon.yaml)",
                    file=sys.stderr,
                )
                return 2
            from sr.horizon.forecast import publish_session

            day = date.fromisoformat(a.date) if a.date else at.date()
            out = {s: publish_session(conn, s, day).prediction_ids for s in a.securities.split(",")}
        elif a.action == "scorecard":  # OQ-98: settled forecasts vs the class_frequency baseline (read only)
            from sr.horizon.scorecard import scorecard

            out = scorecard(conn, at)
        else:
            from sr.horizon.settle import HORIZON_ROWS, settle

            rows = conn.execute("select prediction_id from predictions where target_row_id = any(%s) and status = 'published'",
                                (list(HORIZON_ROWS),)).fetchall()  # fmt: skip
            out = {r["prediction_id"]: settle(conn, r["prediction_id"], at).status for r in rows}
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        conn.close()


def cmd_signals(a: argparse.Namespace) -> int:
    """sr signals ... (DP 6.02-6.08). Prints JSON. Paper commands refuse while signals.paper_enabled is false; nothing here
    sends an order or turns a flag on."""
    from datetime import UTC, date, datetime

    from sr.config import load
    from sr.db import connect
    from sr.signals import definitions as defs

    at = datetime.fromisoformat(a.as_of) if a.as_of else datetime.now(UTC)
    if a.action in ("start-paper", "paper") and not load("signals")["paper_enabled"]:
        print(
            "signals.paper_enabled is false: paper trading is off (turned on by a person in config/signals.yaml)",
            file=sys.stderr,
        )
        return 2
    conn = connect(autocommit=True)
    try:
        out: dict[str, Any]
        if a.action == "define-example":
            ex = load("signals")["example_definition"]
            did = defs.create_definition(
                conn,
                ex["name"],
                ex["rules"],
                (a.models or "").split(",") if a.models else [],
                a.actor or "cli",
            )
            out = {"signal_definition_id": did}
        elif a.action == "backtest":
            from sr.backtest.run import run_backtest

            end = date.fromisoformat(a.end) if a.end else at.date()
            b = run_backtest(
                conn, a.definition, a.securities.split(","), date.fromisoformat(a.start), end, at
            )
            out = {
                "backtest_run_id": b.backtest_run_id,
                "gate_result": b.gate.result,
                "failed_conditions": b.gate.failed_conditions,
                "metrics": {
                    k: b.result.metrics.get(k)
                    for k in ("oos_sessions", "n_trades", "mean_daily_return_ci95", "max_drawdown_pct")
                },
            }
        elif a.action == "start-paper":
            defs.start_paper(conn, a.definition, a.actor or "cli")
            out = {"status": "paper"}
        elif a.action == "paper":
            from sr.signals.paper import run_paper_session

            r = run_paper_session(conn, a.definition, date.fromisoformat(a.date) if a.date else at.date(), at)
            out = {
                "fills": r.fills,
                "signals": r.signals,
                "entries": r.entries,
                "exits": r.exits,
                "deviation": r.deviation,
            }
        elif a.action == "submit":
            out = {"result": defs.submit(conn, a.definition, a.backtest, a.actor or "cli", a.note)}
        else:
            out = {"result": defs.approve(conn, a.definition, a.actor or "cli", a.note or "")}
        print(json.dumps(out, indent=2, default=str))
        return 0
    finally:
        conn.close()


def cmd_dockets(a: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from sr.config import load
    from sr.db import connect
    from sr.events.dockets import Case, poll_case
    from sr.evidence.sources.courtlistener import CourtListenerSource

    cfg = load("dockets")
    src = CourtListenerSource(_transport(a.archive, None, 1.0), archive=bool(a.archive))
    conn = connect()
    rc = 0
    try:
        for c in cfg["cases"]:
            r = poll_case(
                conn, src, Case(c["court"], c["case_number"], str(c["docket_id"])), datetime.now(UTC)
            )
            print(
                f"{c['court']} {c['case_number']}: {r.status}, {len(r.new_entries)} new, {len(r.candidates)} candidates {r.detail}"
            )
            rc = rc or int(r.status != "ok")
    finally:
        conn.close()
    return rc
