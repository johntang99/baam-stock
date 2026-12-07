"""Daily-data freshness and the weekly shadow report (OQ-101). Read only, apart from alerts.

freshness(): for the last closed session (close + `settle_after_close_min`), the daily bars of every bar symbol, the VIX
and — when horizon.enabled — a primary 16:30 forecast per forecast security and target. A lag above the configured
sessions opens a `source_down` alert (ref `daily_bars:<security>`, `daily_bars:sec_vix`, `horizon_forecast:<target>`);
a fresh one resolves it. With $SR_BACKUP_DIR set (the server), the newest finished database dump older than
`backup.max_age_hours` opens `source_down` ref `backup:db` (OQ-107). weekly_report(): that check plus the horizon scorecard (direction vs class_frequency, the
interval comparison of OQ-100, shadow vs primary) and the week's forecast and settlement counts, as plain text.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn
from sr.ops.alerts import open_alert, resolve_alerts
from sr.ops.notify import Alert, Notifier
from sr.timeguard import ensure_utc


def last_closed_session(now: datetime) -> date:
    cal = get_calendar()
    lag = timedelta(minutes=int(load("ops")["freshness"]["settle_after_close_min"]))
    t = ensure_utc(now, "now").to_pydatetime()
    s = cal.session_for_instant(t)
    if s.is_open and s.close_at is not None and s.close_at + lag <= t:
        return s.session_date
    return cal.previous_open_session(s.session_date).session_date


def _lag(have: date | None, want: date) -> int | None:
    """Open sessions after `have` up to and including `want` (None = nothing stored)."""
    if have is None:
        return None
    return 0 if have >= want else len(get_calendar().open_sessions(have + timedelta(days=1), want))


def freshness(conn: Conn, now: datetime) -> list[dict[str, Any]]:
    f = load("ops")["freshness"]
    want = last_closed_session(now)
    syms = [f"sec_{x.lower()}" for x in load("jobs")["daily_data"]["bar_symbols"]]
    rows = {r["security_id"]: r["d"] for r in conn.execute(
        "select security_id, max(session_date) d from daily_bars where security_id = any(%s) and available_at <= %s group by 1",
        ([*syms, "sec_vix"], now)).fetchall()}  # fmt: skip
    out = []
    for sec in [*syms, "sec_vix"]:
        lag = _lag(rows.get(sec), want)
        limit = int(f["vix_max_lag_sessions" if sec == "sec_vix" else "bars_max_lag_sessions"])
        out.append({"ref": f"daily_bars:{sec}", "latest": rows.get(sec), "lag_sessions": lag,
                    "ok": lag is not None and lag <= limit})  # fmt: skip
    if load("horizon")["enabled"]:
        from sr.horizon.settle import HORIZON_ROWS

        secs = list(load("jobs")["daily_data"]["forecast_securities"])
        for row_id, target in sorted(HORIZON_ROWS.items(), key=lambda kv: kv[1]):
            got = {r["security_id"]: r["d"] for r in conn.execute(
                """select p.security_id, max((p.published_at at time zone 'America/New_York')::date) d from predictions p
                    where p.target_row_id = %s and p.is_primary and p.security_id = any(%s) and p.published_at <= %s group by 1""",
                (row_id, secs, now)).fetchall()}  # fmt: skip
            lags = {s: _lag(got.get(s), want) for s in secs}
            late = sorted(s for s, v in lags.items() if v is None or v > int(f["forecast_max_lag_sessions"]))
            out.append({"ref": f"horizon_forecast:{target}", "latest": max(got.values()) if got else None,
                        "lag_sessions": max((v for v in lags.values() if v is not None), default=None),
                        "ok": not late, "late": late})  # fmt: skip
    return out


def backup_freshness(now: datetime) -> dict[str, Any] | None:
    """The newest finished database dump in $SR_BACKUP_DIR (OQ-107): a `baam-stock-*.dump` with its `.sha256` beside it,
    written no later than `now` (a file stamped after `now` is never counted). None when the directory is not configured."""
    b = load("ops")["backup"]
    d = os.environ.get(str(b["dir_env"]), "")
    if not d:
        return None
    t = ensure_utc(now, "now").to_pydatetime()
    done = [(datetime.fromtimestamp(p.stat().st_mtime, UTC), p.name) for p in Path(d).glob("baam-stock-*.dump")
            if p.with_name(p.name + ".sha256").exists()]  # fmt: skip
    seen = [x for x in done if x[0] <= t]
    latest = max(seen) if seen else None
    age = None if latest is None else round((t - latest[0]).total_seconds() / 3600, 1)
    return {"ref": "backup:db", "latest": None if latest is None else latest[1], "age_hours": age,
            "lag_sessions": None, "ok": age is not None and age <= float(b["max_age_hours"])}  # fmt: skip


def check_freshness(conn: Conn, now: datetime, notifier: Notifier | None = None) -> list[dict[str, Any]]:
    """freshness() plus alerts: open `source_down` (warning) for every stale item, resolve the fresh ones."""
    res = freshness(conn, now)
    bk = backup_freshness(now)
    if bk is not None:
        res.append(bk)
    for r in res:
        if r["ok"]:
            resolve_alerts(conn, "source_down", r["ref"], now)
        else:
            extra = f" ({', '.join(r['late'])})" if r.get("late") else ""
            behind = (
                f"{r['age_hours']} h old" if "age_hours" in r else f"{r['lag_sessions']} session(s) behind"
            )
            open_alert(conn, "source_down", r["ref"], "warning", f"{r['ref']} latest {r['latest']}, {behind}{extra}",
                       now, notifier)  # fmt: skip
    return res


def _fmt(x: Any) -> str:
    return "-" if x is None else str(x)


def weekly_report(conn: Conn, now: datetime) -> str:
    from sr.horizon.scorecard import scorecard

    t = ensure_utc(now, "now").to_pydatetime()
    days = int(load("ops")["weekly"]["lookback_days"])
    fresh = freshness(conn, t)
    bk = backup_freshness(t)
    if bk is not None:
        fresh.append(bk)
    card = scorecard(conn, t)
    cnt = conn.execute(
        """select count(*) filter (where p.is_primary) prim, count(*) filter (where not p.is_primary) shadow,
                  count(s.prediction_id) settled
             from predictions p left join prediction_settlements s on s.prediction_id = p.prediction_id
                  and s.is_reporting_version and s.settled_at <= %s
            where p.schedule_slot_id = 's1630_horizon' and p.published_at > %s and p.published_at <= %s""",
        (t, t - timedelta(days=days), t),
    ).fetchone()
    assert cnt is not None
    lines = [f"baam-stock weekly shadow report — {t.date()} (internal research, not investment advice)", "",
             f"Last {days} days: {cnt['prim']} primary and {cnt['shadow']} shadow 16:30 forecasts; {cnt['settled']} of them settled.", "",
             "DATA FRESHNESS (last closed session " + str(last_closed_session(t)) + ")"]  # fmt: skip
    stale = [r for r in fresh if not r["ok"]]
    lines += [f"  STALE {r['ref']}: latest {_fmt(r['latest'])}, "
              + (f"{_fmt(r['age_hours'])} h old" if "age_hours" in r else f"{_fmt(r['lag_sessions'])} behind {r.get('late', '')}")
              for r in stale] or ["  all fresh"]  # fmt: skip
    if bk is not None and bk["ok"]:
        lines.append(f"  database backup: {bk['latest']} ({bk['age_hours']} h old)")
    lines += [
        "",
        "DIRECTION vs class_frequency baseline (Brier, lower is better; diff < 0 = better than baseline)",
    ]
    for m in card["models"]:
        lines.append(f"  {m['target_id']:9} {m['role']:7} {m['model_version_id']}  n={m['n']:4}  brier {m['brier']}"
                     f"  base {_fmt(m['brier_baseline'])}  diff {_fmt(m['diff_vs_baseline'])}  CI {_fmt(m['ci95'])}  {_fmt(m['verdict'])}")  # fmt: skip
    if not card["models"]:
        lines.append("  nothing settled yet")
    lines += ["", "INTERVALS (pinball loss, lower is better; move model vs its sigma-h reference)"]
    for r in card.get("intervals", []):
        lines.append(f"  {r['target_id']:9} {r['role']:7} {r['method']:20} n={r['n']:4}  loss {r['pinball_loss']}  "
                     f"cover {r['coverage_p10_p90']}  diff {_fmt(r.get('diff_vs_sigma_h'))}  CI {_fmt(r.get('ci95'))}  {_fmt(r.get('verdict'))}")  # fmt: skip
    if not card.get("intervals"):
        lines.append("  nothing settled yet")
    lines += ["", "SHADOW vs PRIMARY (same forecasts; mean Brier difference, < 0 = shadow better)"]
    lines += [f"  {r['target_id']:9} {r['shadow_model_version_id']}  n={r['n']}  diff {r['mean_brier_diff']}"
              for r in card["shadow_vs_primary"]] or ["  nothing settled yet"]  # fmt: skip
    lines += [
        "",
        f"Verdicts need {card['min_settled_for_ci']} settled forecasts. Full detail: uv run sr horizon scorecard",
    ]
    return "\n".join(lines)


def send_weekly(conn: Conn, now: datetime, notifier: Notifier) -> bool:
    t = ensure_utc(now, "now").to_pydatetime()
    return notifier.send(
        Alert(f"weekly-{t.date()}", "info", "weekly_report", str(t.date()), weekly_report(conn, t))
    )
