"""DP 2.11 source health, alerts, notifications (AC-36; OQ-65). SYNTHETIC sources; no network calls."""

import json
from datetime import UTC, date, datetime, time, timedelta

import psycopg
import pytest

from sr.calendar.calendar import et_to_utc
from sr.evidence.live import LivePoller
from sr.jobs.queue import enqueue
from sr.ops import notify
from sr.ops.health import PollerHealth, SourceSignal, assess, check_backlog, check_sources
from tests.test_live_evidence import Clock, FakeSource
from tests.test_page_runs import as_user

T = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def open_alerts(conn, ref: str) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    return [
        (r["kind"], r["severity"])
        for r in conn.execute(
            "select kind, severity from alerts where ref = %s and resolved_at is null order by opened_at",
            (ref,),
        )
    ]


def test_ac36_outage_warning_critical_recovery_and_ack(conn, doc_storage) -> None:  # type: ignore[no-untyped-def]
    clock = Clock(T)
    src = FakeSource("src_company_ir", clock, [])
    poller = LivePoller(conn, [src], clock, storage=doc_storage)
    health = PollerHealth(T)
    log = notify.LogNotifier()

    def minute() -> list[dict]:  # type: ignore[type-arg]
        health.record(poller.poll_due())
        return check_sources(conn, health.signals(poller, clock.t), clock.t, log)

    assert minute()[0]["status"] == "healthy"
    src.down = True  # the source stops answering
    seen = {}
    for m in range(1, 17):
        clock.t = T + timedelta(minutes=m)
        seen[m] = (minute()[0]["status"], open_alerts(conn, "src_company_ir"))
    assert seen[4][1] == [] and seen[4][0] == "degraded"  # failing, not yet 5 minutes
    assert seen[5] == ("down", [("source_down", "warning")])  # AC-36: 5 minutes -> warning
    assert seen[14][1] == [("source_down", "warning")]
    assert seen[15][1] == [("source_down", "warning"), ("source_down", "critical")]  # 15 minutes -> critical
    assert [a.severity for a in log.sent] == ["warning", "critical"]  # notified once each

    with as_user(conn, "r1", "researcher"):
        aid = conn.execute(
            "select alert_id from alerts where severity = 'critical' and ref = 'src_company_ir'"
        ).fetchone()["alert_id"]
        first = conn.execute("select ack_alert(%s) as t", (aid,)).fetchone()["t"]
    with as_user(conn, "r2", "researcher"):
        again = conn.execute("select ack_alert(%s) as t", (aid,)).fetchone()["t"]
    row = conn.execute(
        "select acknowledged_by, acknowledged_at from alerts where alert_id = %s", (aid,)
    ).fetchone()
    assert row["acknowledged_by"] == "r1" and row["acknowledged_at"] == first == again  # the first ack stands
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_user(conn, "u1", "viewer"):
        conn.execute("select ack_alert(%s)", (aid,))

    src.down = False  # recovery: the next successful poll closes both alerts
    clock.t = T + timedelta(minutes=30)
    assert minute()[0]["status"] == "degraded"  # answering, but 40 % of the last hour's polls failed
    assert open_alerts(conn, "src_company_ir") == []
    hist = conn.execute(
        "select status, license_scope, verification_status from data_source_health where source_id = 'src_company_ir' order by checked_at"
    ).fetchall()
    assert len(hist) == 18 and hist[0]["license_scope"] == "public" and hist[-1]["status"] == "degraded"


def test_market_feed_only_judged_in_regular_hours() -> None:
    d = date(2026, 12, 1)
    pre = et_to_utc(d, time(9, 10))
    sig = SourceSignal("src_fixture_synthetic", None, pre - timedelta(hours=8), market_data=True)
    assert assess(sig, pre)[0] == "healthy"  # no ticks before the open is normal
    at = et_to_utc(d, time(9, 36))
    assert assess(sig, at) == ("down", 360.0)  # the outage clock starts at the open
    ok = SourceSignal("src_fixture_synthetic", at - timedelta(seconds=2), pre, market_data=True)
    assert assess(ok, at)[0] == "healthy"
    late = SourceSignal("src_fixture_synthetic", at - timedelta(seconds=90), pre, market_data=True)
    assert assess(late, at)[0] == "degraded"


def test_quote_stale_alert(conn) -> None:  # type: ignore[no-untyped-def]
    d = date(2026, 12, 1)
    at = et_to_utc(d, time(10, 30))
    sig = SourceSignal(
        "src_fixture_synthetic", at - timedelta(minutes=6), at - timedelta(hours=2), market_data=True
    )
    check_sources(conn, [sig], at)
    assert open_alerts(conn, "src_fixture_synthetic") == [("quote_stale", "warning")]


def test_settlement_backlog_opens_and_resolves(conn) -> None:  # type: ignore[no-untyped-def]
    jid, _ = enqueue(conn, "settle_due", {"prediction_id": "pred_x"}, "settle_due|pred_x", T)
    assert check_backlog(conn, T + timedelta(minutes=5)) == 0  # not overdue yet
    assert check_backlog(conn, T + timedelta(minutes=11)) == 1
    assert open_alerts(conn, "settle_due") == [("settlement_backlog", "warning")]
    conn.execute("update jobs set status = 'succeeded' where job_id = %s", (jid,))
    assert check_backlog(conn, T + timedelta(minutes=12)) == 0
    assert open_alerts(conn, "settle_due") == []


def test_requeue_dead_job_admin_only(conn) -> None:  # type: ignore[no-untyped-def]
    jid, _ = enqueue(conn, "settle_due", {}, "k", T)
    conn.execute(
        "update jobs set status = 'dead', attempts = 5, last_error = 'boom' where job_id = %s", (jid,)
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege), as_user(conn, "r1", "researcher"):
        conn.execute("select requeue_dead_job(%s)", (jid,))
    with as_user(conn, "a1", "admin"):
        assert conn.execute("select requeue_dead_job(%s) as s", (jid,)).fetchone()["s"] == "queued"
    j = conn.execute("select status, attempts, last_error from jobs where job_id = %s", (jid,)).fetchone()
    assert j["status"] == "queued" and j["attempts"] == 0 and "requeued by a1" in j["last_error"]


def test_notifiers_build_requests_without_sending(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls: list[tuple[str, dict, bytes]] = []  # type: ignore[type-arg]

    def post(url: str, headers: dict, body: bytes) -> int:  # type: ignore[type-arg]
        calls.append((url, headers, body))
        return 200

    a = notify.Alert("alert_1", "critical", "source_down", "src_sec_edgar", "down 16 min (synthetic)")
    assert notify.SlackNotifier("https://hooks.invalid/x", post).send(a)
    assert json.loads(calls[0][2])["text"].startswith("[critical] source_down")
    assert notify.EmailNotifier("https://api.invalid/emails", "k", "from@invalid", "to@invalid", post).send(a)
    assert calls[1][1]["authorization"] == "Bearer k" and json.loads(calls[1][2])["to"] == ["to@invalid"]
    monkeypatch.delenv("OPS_NOTIFY_CHANNEL", raising=False)
    assert isinstance(notify.get_notifier(post), notify.LogNotifier)  # default channel: log, nothing sent
    monkeypatch.setenv("OPS_NOTIFY_CHANNEL", "email")  # the server's override
    for k, v in (
        ("RESEND_API_KEY", "k"),
        ("RESEND_FROM", "from@invalid"),
        ("OPS_ALERT_EMAIL_TO", "to@invalid"),
    ):
        monkeypatch.setenv(k, v)
    assert isinstance(notify.get_notifier(post), notify.EmailNotifier)
    monkeypatch.delenv("OPS_NOTIFY_CHANNEL")
    monkeypatch.setattr(
        notify, "load", lambda name: {"notify": {"channel": "slack", "slack_webhook_env": "NO_SUCH_ENV"}}
    )
    with pytest.raises(RuntimeError):
        notify.get_notifier(post)
    assert notify.should_notify.__module__ == "sr.ops.notify"


def test_runbook_drill_scenarios_pass(conn, raw_quotes) -> None:  # type: ignore[no-untyped-def]
    """DP 2.14: the four drilled scenarios behave as their runbooks say (synthetic)."""
    from sr.ops.drill import run_all, to_markdown

    first = raw_quotes[raw_quotes["ts"] == raw_quotes["ts"].min()]
    closes = {r.security_id: float((r.bid + r.ask) / 2) for r in first.itertuples()}
    scs = run_all(conn, raw_quotes, closes)
    assert [s.passed for s in scs] == [True, True, True, True], to_markdown(scs, "test")
