"""AC-87 (migration 0021 is append-only, trade dates filled) and AC-88 (next_regular_session locks target_trade_date
at publication and never changes it). SYNTHETIC rows (虚构)."""

import json
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from sr.calendar import get_calendar
from sr.calendar.segments import target_trade_date
from tests.conftest import et
from tests.test_settle import LOCKED, NVDA, setup_models

MON, TUE = date(2026, 12, 7), date(2026, 12, 8)


def sync_sessions(conn) -> None:  # type: ignore[no-untyped-def]
    cal = get_calendar()
    for s in cal.sessions(date(2026, 12, 1), date(2026, 12, 31)):
        conn.execute(
            """insert into trading_sessions (exchange, session_date, status, open_at, close_at, source, calendar_version)
               values ('XNYS', %s, %s, %s, %s, %s, %s) on conflict do nothing""",
            (s.session_date, s.status, s.open_at, s.close_at, s.source, s.calendar_version),
        )


def insert_pred(
    conn, pid: str, target_row_id: str, pub: datetime, status: str = "abstained", **extra
) -> None:  # type: ignore[no-untyped-def]
    run = f"run_{pid}"
    conn.execute(
        """insert into prediction_runs (run_id, trigger_type, snapshot_id, feature_snapshot_id, model_version_id,
                      calibration_version, baseline_model_version_id, publish_deadline, published_at, idempotency_key)
           values (%s, 'scheduled', 'snap_t', 'f', 'mdl_t', 'c', 'mdl_b', %s, %s, %s)""",
        (run, pub, pub, run),
    )
    vals = {
        "prediction_id": pid,
        "run_id": run,
        "target_row_id": target_row_id,
        "security_id": NVDA,
        "status": status,
        "abstain_reason": "model_not_validated" if status == "abstained" else None,
        "display_tier": "internal_shadow",
        "is_primary": False,
        "sampling_rule": "on_demand",
        "valid_until": pub + timedelta(hours=20),
        "locked": json.dumps(LOCKED),
        "published_at": pub,
        **extra,
    }
    cols = list(vals)
    conn.execute(
        f"insert into predictions ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
        [vals[c] for c in cols],
    )


def test_sql_trade_date_matches_python(conn) -> None:  # type: ignore[no-untyped-def]
    sync_sessions(conn)
    from sr.calendar.segments import trade_date_of

    for t in [et(date(2026, 12, 6), "21:30"), et(MON, "20:30"), et(MON, "21:00"), et(date(2026, 12, 12), "10:00"),
              et(date(2026, 12, 24), "21:30"), et(date(2026, 12, 25), "21:30")]:  # fmt: skip
        got = conn.execute("select sr_trade_date(%s) d", (t,)).fetchone()["d"]
        assert got == trade_date_of(t), t


def test_reference_quotes_get_trade_date_and_venue(conn) -> None:  # type: ignore[no-untyped-def]
    sync_sessions(conn)
    ts = et(date(2026, 12, 6), "22:15")  # Sunday night: Monday's overnight
    conn.execute(
        """insert into reference_quotes (quote_id, security_id, quote_ts, received_at, session_type, bid, ask, mid,
                      price_type, is_qualifying, quote_rule_version, vendor_source_id)
           values ('rq_on1', %s, %s, %s, 'overnight', 100, 100.2, 100.1, 'nbbo_mid', true, 'qr-0.2', 'src_fixture_synthetic')""",
        (NVDA, ts, ts),
    )
    r = conn.execute(
        "select trade_date, venue_scope, is_form_t from reference_quotes where quote_id = 'rq_on1'"
    ).fetchone()
    assert (r["trade_date"], r["venue_scope"], r["is_form_t"]) == (MON, "sip_nms", False)


@pytest.mark.parametrize(
    "pub,expected",
    [
        (et(MON, "16:30"), TUE),
        (et(MON, "22:00"), TUE),  # already in Tuesday's overnight: not Wednesday (AC-88)
        (et(date(2026, 12, 11), "19:00"), date(2026, 12, 14)),
    ],
)
def test_next_regular_session_locks_target_trade_date(conn, pub: datetime, expected: date) -> None:  # type: ignore[no-untyped-def]
    sync_sessions(conn)
    setup_models(conn)
    # writer sets it explicitly (sr.forecast.run) ...
    insert_pred(
        conn, "pred_nrs_a", "tgt_next_regular_session_v1", pub, target_trade_date=target_trade_date(pub)
    )
    # ... and a writer that forgets gets the same value from the database
    insert_pred(conn, "pred_nrs_b", "tgt_next_regular_session_v1", pub)
    insert_pred(conn, "pred_r60", "tgt_regular_60m_v1", pub)  # other targets: none
    got = {r["prediction_id"]: r["target_trade_date"] for r in conn.execute(
        "select prediction_id, target_trade_date from predictions where prediction_id like 'pred_%'")}  # fmt: skip
    assert got == {"pred_nrs_a": expected, "pred_nrs_b": expected, "pred_r60": None}
    with pytest.raises(psycopg.errors.RaiseException, match="target_trade_date is locked"):
        conn.execute("update predictions set target_trade_date = %s where prediction_id = 'pred_nrs_a'",
                     (expected + timedelta(days=1),))  # fmt: skip


def test_python_target_trade_date_utc_inputs() -> None:
    assert target_trade_date(datetime(2026, 12, 8, 3, 0, tzinfo=UTC)) == TUE  # Mon 22:00 ET
