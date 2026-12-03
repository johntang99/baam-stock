"""AC-86: 23/5 session segments, 21:00 ET trade-date cutover, regime switch, holidays and DST (D-49, contract-1.5).

AC-88 (part): next_regular_session's target trade date follows the trade-date rule (D-51).
"""

from datetime import UTC, date, datetime

import pytest

from sr.calendar import segments as seg
from sr.calendar.segments import (
    regime_at,
    segments,
    session_tag_of,
    target_trade_date,
    trade_date_of,
    trade_date_window,
)
from sr.timeguard import NaiveDatetimeError
from tests.conftest import et

SUN, MON, TUE, FRI, SAT = (date(2026, 12, d) for d in (6, 7, 8, 11, 12))


@pytest.mark.parametrize(
    "d,hhmm,tag,td",
    [
        (SUN, "20:59", "closed", MON),  # weekend until the first 21:00
        (SUN, "21:00", "overnight", MON),  # first SIP overnight session: Sunday 21:00 belongs to Monday
        (SUN, "23:30", "overnight", MON),
        (MON, "03:54", "overnight", MON),
        (MON, "03:55", "transition", MON),
        (MON, "04:00", "pre_market", MON),
        (MON, "09:30", "regular", MON),
        (MON, "15:59", "regular", MON),
        (MON, "16:00", "post_market", MON),
        (MON, "20:00", "break", MON),
        (MON, "20:59", "break", MON),
        (MON, "21:00", "overnight", TUE),  # 21:00 cutover
        (FRI, "19:59", "post_market", FRI),
        (FRI, "20:30", "closed", FRI),  # no break into a weekend
        (SAT, "12:00", "closed", date(2026, 12, 14)),
    ],
)
def test_segments_and_trade_date(d: date, hhmm: str, tag: str, td: date) -> None:
    assert session_tag_of(et(d, hhmm)) == (tag, td)


def test_legacy_regime_has_no_overnight() -> None:
    thu, fri = date(2026, 12, 3), date(2026, 12, 4)
    assert session_tag_of(et(thu, "22:00")) == ("closed", fri)
    assert session_tag_of(et(fri, "02:00")) == ("closed", fri)
    assert session_tag_of(et(fri, "05:00")) == ("pre_market", fri)
    assert session_tag_of(et(thu, "20:30")) == ("closed", thu)  # no break before the regime
    assert [s.tag for s in segments(fri)] == ["pre_market", "regular", "post_market"]
    assert regime_at(et(SUN, "20:59")) == "legacy" and regime_at(et(SUN, "21:00")) == "nms_23x5"


def test_regime_delay_is_config_only(monkeypatch: pytest.MonkeyPatch) -> None:
    base = seg.cfg()
    monkeypatch.setattr(seg, "cfg", lambda: {**base, "regime_effective_from": "2027-01-24T21:00:00-05:00"})
    assert session_tag_of(et(SUN, "21:30")) == ("closed", MON)
    assert session_tag_of(et(date(2027, 1, 24), "21:30")) == ("overnight", date(2027, 1, 25))


def test_holidays_and_half_days() -> None:
    # Thanksgiving 2027 (Thu): Wednesday evening is closed, the holiday evening opens Friday's overnight
    assert session_tag_of(et(date(2027, 11, 24), "21:30")) == ("closed", date(2027, 11, 26))
    assert session_tag_of(et(date(2027, 11, 25), "21:30")) == ("overnight", date(2027, 11, 26))
    # half day: regular to 13:00, post-market to 17:00 (to_verify), then closed into the weekend
    assert session_tag_of(et(date(2027, 11, 26), "13:30")) == ("post_market", date(2027, 11, 26))
    assert session_tag_of(et(date(2027, 11, 26), "17:30"))[0] == "closed"
    # Christmas 2026 (Fri): Thursday half day, then closed until Sunday 21:00
    assert session_tag_of(et(date(2026, 12, 24), "17:30"))[0] == "closed"
    assert session_tag_of(et(date(2026, 12, 25), "21:30")) == ("closed", date(2026, 12, 28))
    assert session_tag_of(et(date(2026, 12, 27), "21:30")) == ("overnight", date(2026, 12, 28))
    # Monday holiday (MLK 2027-01-18): Sunday night closed, Monday 21:00 opens Tuesday
    assert session_tag_of(et(date(2027, 1, 17), "21:30")) == ("closed", date(2027, 1, 19))
    assert session_tag_of(et(date(2027, 1, 18), "21:30")) == ("overnight", date(2027, 1, 19))


@pytest.mark.parametrize(
    "td,start_utc",
    [
        (
            date(2027, 3, 15),
            datetime(2027, 3, 15, 1, 0, tzinfo=UTC),
        ),  # Sun 2027-03-14 21:00 EDT (DST began that day)
        (date(2027, 3, 12), datetime(2027, 3, 12, 2, 0, tzinfo=UTC)),  # Thu 21:00 EST
        (date(2027, 11, 8), datetime(2027, 11, 8, 2, 0, tzinfo=UTC)),  # Sun 2027-11-07 21:00 EST (DST ended)
    ],
)
def test_dst_overnight_start(td: date, start_utc: datetime) -> None:
    on = segments(td)[0]
    assert on.tag == "overnight" and on.start == start_utc
    assert trade_date_window(td)[0] == start_utc


def test_window_and_segments_are_contiguous() -> None:
    s = segments(MON)
    assert [x.tag for x in s] == ["overnight", "transition", "pre_market", "regular", "post_market", "break"]
    assert all(a.end == b.start for a, b in zip(s, s[1:], strict=False))
    assert trade_date_window(MON) == (et(SUN, "21:00"), et(MON, "20:00"))
    with pytest.raises(ValueError):
        segments(SAT)


@pytest.mark.parametrize(
    "pub,target",
    [
        (et(MON, "16:30"), TUE),
        (et(MON, "22:00"), TUE),  # already inside Tuesday's overnight: still Tuesday, not Wednesday
        (et(TUE, "02:00"), TUE),
        (et(TUE, "08:30"), TUE),
        (et(TUE, "09:31"), date(2026, 12, 9)),
        (et(FRI, "19:00"), date(2026, 12, 14)),
        (et(SUN, "21:30"), MON),
    ],
)
def test_target_trade_date(pub: datetime, target: date) -> None:
    assert target_trade_date(pub) == target


def test_naive_instants_rejected() -> None:
    with pytest.raises(NaiveDatetimeError):
        trade_date_of(datetime(2026, 12, 7, 22, 0))  # noqa: DTZ001 (deliberately naive)
