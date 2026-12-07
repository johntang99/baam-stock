"""Daily-data freshness alerts and the weekly shadow report (OQ-101). SYNTHETIC bars (虚构)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sr.config import load
from sr.horizon.bars import SyntheticDailyBars, ingest_bars
from sr.ops.notify import LogNotifier
from sr.ops.weekly import check_freshness, freshness, last_closed_session, send_weekly, weekly_report

NVDA = "sec_nvda"


def _ref(res: list[dict], ref: str) -> dict:  # type: ignore[type-arg]
    return next(r for r in res if r["ref"] == ref)


def test_last_closed_session_waits_for_close_plus_lag() -> None:
    assert last_closed_session(datetime(2026, 12, 4, 20, 0, tzinfo=UTC)) == date(
        2026, 12, 3
    )  # 15:00 ET: still open
    assert last_closed_session(datetime(2026, 12, 4, 22, 5, tzinfo=UTC)) == date(
        2026, 12, 4
    )  # close + 60 min
    assert last_closed_session(datetime(2026, 12, 6, 15, 0, tzinfo=UTC)) == date(2026, 12, 4)  # Sunday


def test_freshness_alerts_open_and_resolve(conn, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    src = SyntheticDailyBars([NVDA], date(2026, 11, 2), date(2026, 12, 4), seed=5)
    bars = src.bars([NVDA], date(2026, 11, 2), date(2026, 12, 4))
    ingest_bars(conn, bars[bars["session_date"] <= date(2026, 12, 3)].reset_index(drop=True), src.source_id)
    note = LogNotifier()
    late = datetime(2026, 12, 4, 23, 0, tzinfo=UTC)
    r = _ref(check_freshness(conn, late, note), f"daily_bars:{NVDA}")
    assert not r["ok"] and r["lag_sessions"] == 1 and r["latest"] == date(2026, 12, 3)
    assert any(a.ref == f"daily_bars:{NVDA}" for a in note.sent)
    assert _ref(freshness(conn, datetime(2026, 12, 4, 20, 0, tzinfo=UTC)), f"daily_bars:{NVDA}")[
        "ok"
    ]  # before close
    # negative: a stored bar whose available_at is after `now` does not count (no reading ahead)
    ingest_bars(conn, bars[bars["session_date"] == date(2026, 12, 4)].reset_index(drop=True), src.source_id)
    avail = conn.execute("select available_at from daily_bars where security_id = %s and session_date = '2026-12-04'",
                         (NVDA,)).fetchone()["available_at"]  # fmt: skip
    monkeypatch.setitem(
        load("ops")["freshness"], "settle_after_close_min", 0
    )  # 12-04 counts from its close (21:00 UTC)
    assert avail > datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
    assert not _ref(freshness(conn, avail - timedelta(minutes=1)), f"daily_bars:{NVDA}")["ok"]
    assert _ref(check_freshness(conn, avail, note), f"daily_bars:{NVDA}")["ok"]
    open_ = conn.execute("select count(*) n from alerts where kind = 'source_down' and ref = %s and resolved_at is null",
                         (f"daily_bars:{NVDA}",)).fetchone()["n"]  # fmt: skip
    assert open_ == 0  # resolved once fresh


def test_weekly_report_text_and_send(conn) -> None:  # type: ignore[no-untyped-def]
    now = datetime(2026, 12, 7, 13, 30, tzinfo=UTC)
    text = weekly_report(conn, now)
    assert (
        "DATA FRESHNESS" in text
        and "DIRECTION" in text
        and "INTERVALS" in text
        and "not investment advice" in text
    )
    assert "STALE daily_bars:sec_vix" in text  # nothing stored in this database
    note = LogNotifier()
    assert (
        send_weekly(conn, now, note)
        and note.sent[0].kind == "weekly_report"
        and note.sent[0].severity == "info"
    )


def _dump(d, name: str, at: datetime, finished: bool = True) -> None:  # type: ignore[no-untyped-def]
    import os

    p = d / name
    p.write_bytes(b"synthetic dump")  # 虚构: not a real archive
    if finished:
        (d / (name + ".sha256")).write_text("x  " + name + "\n")
    os.utime(p, (at.timestamp(), at.timestamp()))


def test_backup_freshness_counts_finished_dumps_known_by_now(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from sr.ops.weekly import backup_freshness

    now = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)
    monkeypatch.delenv("SR_BACKUP_DIR", raising=False)
    assert backup_freshness(now) is None  # laptop / CI: no check
    monkeypatch.setenv("SR_BACKUP_DIR", str(tmp_path))
    r = backup_freshness(now)
    assert r is not None and not r["ok"] and r["latest"] is None  # configured but empty: alert
    _dump(tmp_path, "baam-stock-20261206T071500Z.dump", now - timedelta(hours=54))
    _dump(
        tmp_path, "baam-stock-20261208T071500Z.dump", now - timedelta(hours=6), finished=False
    )  # no checksum yet
    r = backup_freshness(now)
    assert (
        r is not None
        and not r["ok"]
        and r["latest"] == "baam-stock-20261206T071500Z.dump"
        and r["age_hours"] == 54.0
    )
    _dump(tmp_path, "baam-stock-20261207T071500Z.dump", now - timedelta(hours=30))
    r = backup_freshness(now)
    assert r is not None and r["ok"] and r["latest"] == "baam-stock-20261207T071500Z.dump"
    # negative: a dump stamped after `now` is never counted
    _dump(tmp_path, "baam-stock-20261209T071500Z.dump", now + timedelta(hours=18))
    assert backup_freshness(now)["latest"] == "baam-stock-20261207T071500Z.dump"  # type: ignore[index]


def test_stale_backup_opens_and_resolves_an_alert(conn, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    now = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)
    monkeypatch.setenv("SR_BACKUP_DIR", str(tmp_path))
    _dump(tmp_path, "baam-stock-20261206T071500Z.dump", now - timedelta(hours=54))
    note = LogNotifier()
    r = _ref(check_freshness(conn, now, note), "backup:db")
    assert not r["ok"] and any(a.ref == "backup:db" and "54.0 h old" in a.message for a in note.sent)
    _dump(tmp_path, "baam-stock-20261208T071500Z.dump", now - timedelta(hours=6))
    assert _ref(check_freshness(conn, now, note), "backup:db")["ok"]
    assert (
        conn.execute(
            "select count(*) n from alerts where kind = 'source_down' and ref = 'backup:db' and resolved_at is null"
        ).fetchone()["n"]
        == 0
    )
