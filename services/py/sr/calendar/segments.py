"""23/5 session segments and trade dates (D-49; contract-1.5; config/session_23x5.yaml).

A trade date D is made of, in order (ET): overnight (D-1 21:00 -> D 03:55), transition (03:55 -> 04:00), pre_market
(04:00 -> open), regular (open -> close; exchange_calendars), post_market (close -> 20:00, 17:00 after a half day),
break (20:00 -> 21:00, only when the next trade date's overnight starts that evening). Everything else is `closed`.

- The trade date switches at 21:00 ET (a session belongs to the day on which it ends): Sunday 21:30 -> Monday.
- A holiday evening opens the next trade date: Thanksgiving 21:00 starts Friday's overnight.
- Before `regime_effective_from` (legacy) the overnight, transition and break segments do not exist.
- All instants are UTC; the trade date is a separate `date`, never re-derived from a timestamp downstream.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from sr.calendar.calendar import ET, TradingCalendar, et_to_utc, get_calendar
from sr.config import load
from sr.timeguard import ensure_utc

SessionTag = Literal["overnight", "transition", "pre_market", "regular", "post_market", "break", "closed"]
Regime = Literal["legacy", "nms_23x5"]


@dataclass(frozen=True)
class Segment:
    tag: SessionTag
    trade_date: date
    start: datetime  # UTC, inclusive
    end: datetime  # UTC, exclusive


def cfg() -> dict[str, Any]:
    return dict(load("session_23x5"))


def _t(key: str) -> time:
    h, m = str(cfg()[key]).split(":")
    return time(int(h), int(m))


def regime_effective_from() -> datetime:
    return datetime.fromisoformat(str(cfg()["regime_effective_from"])).astimezone(UTC)


def regime_at(ts: datetime) -> Regime:
    t = ensure_utc(ts, "ts").to_pydatetime()
    return "nms_23x5" if t >= regime_effective_from() else "legacy"


def _next_open_after(d: date, cal: TradingCalendar) -> date:
    x = d + timedelta(days=1)
    for _ in range(30):
        if cal.session(x).is_open:
            return x
        x += timedelta(days=1)
    raise RuntimeError(f"no open session within 30 days after {d}")


def trade_date_of(ts: datetime, cal: TradingCalendar | None = None) -> date:
    """Trade date an instant belongs to (21:00 ET cutover). Instants on closed days roll to the next trade date."""
    cal = cal or get_calendar()
    local = ensure_utc(ts, "ts").to_pydatetime().astimezone(ET)
    d = local.date()
    if local.time() >= _t("trade_date_cutover_et"):
        return _next_open_after(d, cal)
    return d if cal.session(d).is_open else _next_open_after(d, cal)


def segments(trade_date: date, cal: TradingCalendar | None = None) -> list[Segment]:
    """The segments of one trade date in time order (closed time between them is not listed)."""
    cal = cal or get_calendar()
    s = cal.session(trade_date)
    if not s.is_open or s.open_at is None or s.close_at is None:
        raise ValueError(f"{trade_date} is not a trade date")
    d = trade_date
    eff = regime_effective_from()
    post_end = et_to_utc(
        d, _t("early_close_post_market_end_et" if s.status == "early_close" else "post_market_end_et")
    )
    out: list[Segment] = []
    on_start = et_to_utc(d - timedelta(days=1), _t("overnight_start_et"))
    on_end = et_to_utc(d, _t("overnight_end_et"))
    pre = et_to_utc(d, _t("pre_market_start_et"))
    if on_start >= eff:
        out += [Segment("overnight", d, on_start, on_end), Segment("transition", d, on_end, pre)]
    out += [
        Segment("pre_market", d, pre, s.open_at),
        Segment("regular", d, s.open_at, s.close_at),
        Segment("post_market", d, s.close_at, post_end),
    ]
    brk_end = et_to_utc(d, _t("overnight_start_et"))
    nxt = _next_open_after(d, cal)
    if brk_end >= eff and nxt == d + timedelta(days=1) and post_end < brk_end:
        out.append(Segment("break", d, post_end, brk_end))
    return out


def session_tag_of(ts: datetime, cal: TradingCalendar | None = None) -> tuple[SessionTag, date]:
    """(session_tag, trade_date) of an instant."""
    cal = cal or get_calendar()
    t = ensure_utc(ts, "ts").to_pydatetime()
    d = trade_date_of(t, cal)
    for seg in segments(d, cal):
        if seg.start <= t < seg.end:
            return seg.tag, d
    return "closed", d


def trade_date_window(trade_date: date, cal: TradingCalendar | None = None) -> tuple[datetime, datetime]:
    """Archive window of a trade date: previous calendar day 21:00 ET -> end of its post-market (UTC)."""
    segs = segments(trade_date, cal)
    start = et_to_utc(trade_date - timedelta(days=1), _t("overnight_start_et"))
    return start, segs[-1].end if segs[-1].tag != "break" else segs[-2].end


def target_trade_date(published_at: datetime, cal: TradingCalendar | None = None) -> date:
    """D-51: the first trade date whose regular segment has not started at publication (locked at publish).

    Monday 22:00 ET is already inside Tuesday's overnight; Tuesday's regular has not started, so the target is Tuesday.
    """
    cal = cal or get_calendar()
    return cal.next_open_session_after(ensure_utc(published_at, "published_at").to_pydatetime()).session_date
