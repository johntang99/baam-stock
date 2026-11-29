"""DP 2.19 macro first releases (AC-46; DC macro_releases; OQ-67). SYNTHETIC ALFRED-format fixture (虚构 values)."""

from datetime import UTC, date, datetime, time

import psycopg
import pytest

from sr.calendar.calendar import et_to_utc
from sr.evidence.sources.alfred import AlfredSource, Vintage
from sr.evidence.sources.transport import ArchiveTransport
from sr.macro.releases import (
    backfill,
    latest_as_of,
    macro_features,
    read_vintage,
    store_vintages,
    value_as_of,
)
from sr.timeguard import LookaheadError
from tests.conftest import EVIDENCE_ARCHIVE

START, END = date(2026, 9, 1), date(2026, 12, 31)


def et(d: date, hh: int, mm: int = 0) -> datetime:
    return et_to_utc(d, time(hh, mm))


@pytest.fixture
def cpi(conn):  # type: ignore[no-untyped-def]
    return backfill(conn, AlfredSource(ArchiveTransport(EVIDENCE_ARCHIVE)), ["CPIAUCSL"], START, END)[
        "CPIAUCSL"
    ]


def test_parse_vintages() -> None:
    vs = AlfredSource(ArchiveTransport(EVIDENCE_ARCHIVE)).vintages("CPIAUCSL", START, END)
    assert len(vs) == 6  # the '.' (missing) observation is skipped
    assert Vintage("CPIAUCSL", "2026-10", date(2026, 11, 12), 327.104) in vs
    with pytest.raises(KeyError):
        AlfredSource(ArchiveTransport(EVIDENCE_ARCHIVE)).vintages("NOT_A_SERIES", START, END)


def test_live_needs_api_key(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FRED_API_KEY"):
        AlfredSource(ArchiveTransport(EVIDENCE_ARCHIVE), archive=False).url("CPIAUCSL", START, END)


def test_ac46_replay_reads_first_release_not_revision(conn, cpi) -> None:  # type: ignore[no-untyped-def]
    assert (cpi.inserted, cpi.first_releases) == (6, 3)
    rows = conn.execute(
        "select vintage_date, value, is_first_release, release_at, available_at from macro_releases "
        "where reference_period = '2026-10' order by vintage_date"
    ).fetchall()
    assert [(float(r["value"]), r["is_first_release"]) for r in rows] == [
        (327.104, True),
        (327.2, False),
    ]  # both kept
    assert rows[0]["release_at"] == et(date(2026, 11, 12), 8, 30) == rows[0]["available_at"]

    release_day = et(date(2026, 11, 12), 9, 0)  # CPI day, 09:00 ET
    f = macro_features(conn, ["CPIAUCSL"], release_day)["CPIAUCSL"]
    assert f is not None and f["reference_period"] == "2026-10" and f["value"] == pytest.approx(327.104)
    assert f["is_first_release"] and f["vintage_date"] == date(2026, 11, 12)
    # the previous month as known that morning: its revised value published at the same release
    assert f["change"] == pytest.approx(327.104 - 326.6)
    before = et(date(2026, 11, 12), 8, 29)
    assert latest_as_of(conn, "CPIAUCSL", before)["reference_period"] == "2026-09"  # Oct not out yet
    assert float(value_as_of(conn, "CPIAUCSL", "2026-09", before)["value"]) == pytest.approx(
        326.5
    )  # first release
    later = macro_features(conn, ["CPIAUCSL"], et(date(2026, 12, 11), 9))["CPIAUCSL"]
    assert later is not None and later["value"] == pytest.approx(327.2) and not later["is_first_release"]


def test_ac46_reading_a_future_vintage_raises(conn, cpi) -> None:  # type: ignore[no-untyped-def]
    t = et(date(2026, 11, 12), 9)
    assert float(read_vintage(conn, "CPIAUCSL", "2026-10", date(2026, 11, 12), t)["value"]) == pytest.approx(
        327.104
    )
    with pytest.raises(LookaheadError):
        read_vintage(conn, "CPIAUCSL", "2026-10", date(2026, 12, 10), t)  # the revision is not out yet
    with pytest.raises(LookaheadError):
        read_vintage(conn, "CPIAUCSL", "2026-10", date(2026, 11, 12), et(date(2026, 11, 12), 8, 29))


def test_backfill_is_idempotent_and_append_only(conn, cpi) -> None:  # type: ignore[no-untyped-def]
    again = backfill(conn, AlfredSource(ArchiveTransport(EVIDENCE_ARCHIVE)), ["CPIAUCSL"], START, END)[
        "CPIAUCSL"
    ]
    assert (again.inserted, again.existing) == (0, 6)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update macro_releases set value = 1 where reference_period = '2026-10'")
    with pytest.raises(
        ValueError, match="predates"
    ):  # an older vintage cannot appear after the first release
        store_vintages(conn, "src_alfred", [Vintage("CPIAUCSL", "2026-10", date(2026, 11, 1), 327.0)])


def test_live_vintage_available_when_received(conn) -> None:  # type: ignore[no-untyped-def]
    recv = datetime(2026, 11, 12, 13, 31, 5, tzinfo=UTC)  # received 35 s after the 08:30 ET release
    store_vintages(
        conn, "src_alfred", [Vintage("PAYEMS", "2026-10", date(2026, 11, 12), 159800.0)], received_at=recv
    )
    r = conn.execute(
        "select available_at, is_first_release from macro_releases where series_id = 'PAYEMS'"
    ).fetchone()
    assert r["available_at"] == recv and r["is_first_release"]
