"""Macro releases: first-release backfill and point-in-time reads (DP 2.19; AC-46; DC macro_releases; OQ-67).

- Each vintage is one append-only row. The earliest vintage of a (series, reference period) is the first release
  (`is_first_release`); a later revision is a new row and never replaces it.
- A vintage is available at its official release time (config/macro.yaml `release_time_et` on the vintage date);
  replay and training read only rows with available_at <= T, and asking for a vintage that was not yet
  available raises LookaheadError.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from sr.calendar.calendar import et_to_utc
from sr.config import load
from sr.db import Conn
from sr.evidence.sources.alfred import AlfredSource, Vintage
from sr.timeguard import LookaheadError, ensure_utc


def release_at(series_id: str, vintage_date: date) -> datetime:
    hh, mm = str(load("macro")["series"][series_id]["release_time_et"]).split(":")
    return et_to_utc(vintage_date, time(int(hh), int(mm)))


def release_id(v: Vintage) -> str:
    return f"mrel_{v.series_id.lower()}_{v.reference_period}_{v.vintage_date:%Y%m%d}"


@dataclass
class BackfillResult:
    inserted: int = 0
    existing: int = 0
    first_releases: int = 0


def store_vintages(
    conn: Conn, source_id: str, vs: list[Vintage], received_at: datetime | None = None
) -> BackfillResult:
    """Idempotent. received_at = None for an archived backfill (available at the official release time)."""
    out = BackfillResult()
    with conn.transaction():
        for v in sorted(vs, key=lambda x: (x.series_id, x.reference_period, x.vintage_date)):
            rel = release_at(v.series_id, v.vintage_date)
            avail = (
                rel
                if received_at is None
                else max(rel, ensure_utc(received_at, "received_at").to_pydatetime())
            )
            first = conn.execute(
                """select vintage_date from macro_releases where series_id = %s and reference_period = %s
                    and is_first_release""",
                (v.series_id, v.reference_period),
            ).fetchone()
            if first is not None and first["vintage_date"] > v.vintage_date:
                raise ValueError(
                    f"{v.series_id} {v.reference_period}: vintage {v.vintage_date} predates the stored first release "
                    f"{first['vintage_date']} — backfill the series from its start instead"
                )
            is_first = first is None
            r = conn.execute(
                """insert into macro_releases (release_id, series_id, reference_period, vintage_date, value,
                     is_first_release, release_at, source_id, available_at)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   on conflict (series_id, reference_period, vintage_date) do nothing returning release_id""",
                (
                    release_id(v),
                    v.series_id,
                    v.reference_period,
                    v.vintage_date,
                    v.value,
                    is_first,
                    rel,
                    source_id,
                    avail,
                ),
            ).fetchone()
            if r is None:
                out.existing += 1
            else:
                out.inserted += 1
                out.first_releases += int(is_first)
    return out


def backfill(
    conn: Conn, src: AlfredSource, series_ids: list[str], start: date, end: date
) -> dict[str, BackfillResult]:
    return {s: store_vintages(conn, src.source_id, src.vintages(s, start, end)) for s in series_ids}


def _asof(as_of: datetime) -> datetime:
    return ensure_utc(as_of, "as_of").to_pydatetime()


def read_vintage(
    conn: Conn, series_id: str, reference_period: str, vintage_date: date, as_of: datetime
) -> dict[str, Any]:
    """One specific vintage; refuses one that was not yet available at as_of (DC §4, AC-46)."""
    r = conn.execute(
        "select * from macro_releases where series_id = %s and reference_period = %s and vintage_date = %s",
        (series_id, reference_period, vintage_date),
    ).fetchone()
    if r is None:
        raise KeyError(f"{series_id} {reference_period} vintage {vintage_date}")
    if r["available_at"] > _asof(as_of):
        raise LookaheadError(
            f"{series_id} {reference_period} vintage {vintage_date} available_at {r['available_at'].isoformat()} "
            f"is after as_of {_asof(as_of).isoformat()}"
        )
    return dict(r)


def value_as_of(conn: Conn, series_id: str, reference_period: str, as_of: datetime) -> dict[str, Any] | None:
    """The value of one reference period as it was known at as_of (latest available vintage)."""
    r = conn.execute(
        """select * from macro_releases where series_id = %s and reference_period = %s and available_at <= %s
            order by vintage_date desc limit 1""",
        (series_id, reference_period, _asof(as_of)),
    ).fetchone()
    return dict(r) if r else None


def latest_as_of(conn: Conn, series_id: str, as_of: datetime) -> dict[str, Any] | None:
    """The newest reference period published by as_of, at its latest available vintage."""
    r = conn.execute(
        """select reference_period from macro_releases where series_id = %s and available_at <= %s
            order by reference_period desc limit 1""",
        (series_id, _asof(as_of)),
    ).fetchone()
    return value_as_of(conn, series_id, r["reference_period"], as_of) if r else None


def macro_features(conn: Conn, series_ids: list[str], as_of: datetime) -> dict[str, dict[str, Any] | None]:
    """Point-in-time macro inputs: latest value, its vintage, whether it is the first release, and the change
    from the previous period as both were known at as_of."""
    out: dict[str, dict[str, Any] | None] = {}
    for s in series_ids:
        cur = latest_as_of(conn, s, as_of)
        if cur is None:
            out[s] = None
            continue
        y, m = (int(x) for x in cur["reference_period"].split("-"))
        prev_period = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        prev = value_as_of(conn, s, prev_period, as_of)
        out[s] = {
            "reference_period": cur["reference_period"],
            "value": float(cur["value"]),
            "vintage_date": cur["vintage_date"],
            "is_first_release": bool(cur["is_first_release"]),
            "release_at": cur["release_at"],
            "change": float(cur["value"]) - float(prev["value"]) if prev else None,
            "change_pct": (float(cur["value"]) / float(prev["value"]) - 1) * 100
            if prev and float(prev["value"])
            else None,
        }
    return out
