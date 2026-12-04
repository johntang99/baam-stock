"""Event features for market_event_logit (DP 3.02; config/train_candidates.yaml event_features, evf-0.1; OQ-72).

An event counts from the moment the system first had evidence for it (the earliest `event_evidence.available_at`
for the security), never from the source's own publish time: that is what a forecast made then could have known.
`event_features()` refuses event times after its as_of; `add_event_features()` filters per row before calling it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.db import Conn
from sr.timeguard import assert_not_after, ensure_utc


def _cfg() -> dict[str, Any]:
    return dict(load("train_candidates")["event_features"])


def names() -> list[str]:
    return list(_cfg()["names"])


def event_features(
    known_at: Sequence[datetime | pd.Timestamp], as_of: datetime | pd.Timestamp
) -> dict[str, float]:
    """known_at: when each of the security's events became known (all must be <= as_of)."""
    cfg = _cfg()
    t = ensure_utc(as_of, "as_of")
    assert_not_after(list(known_at), t, "event known_at")
    ks = sorted(ensure_utc(k, "known_at") for k in known_at)
    window = t - timedelta(hours=float(cfg["active_hours"]))
    recent = [k for k in ks if k > window]
    since = (t - ks[-1]).total_seconds() / 60 if ks else float(cfg["none_minutes"])
    return {
        "event_active": 1.0 if recent else 0.0,
        "event_log_minutes_since": math.log1p(min(max(since, 0.0), float(cfg["none_minutes"]))),
        "event_count_72h": float(len(recent)),
    }


def event_times(conn: Conn, security_ids: Sequence[str], as_of: datetime) -> pd.DataFrame:
    """(security_id, event_id, known_at, category) for events known by as_of. Evidence held for compliance review
    (`restricted_review`) never counts: features and public pages exclude it (MP 附录 B; DP 3.13)."""
    rows = conn.execute(
        """select l.security_id, ev.event_id, min(ev.available_at) as known_at, e.category::text as category
             from event_evidence ev join event_security_links l on l.event_id = ev.event_id
             join events e on e.event_id = ev.event_id
            where l.security_id = any(%s) and ev.available_at <= %s and ev.visibility <> 'restricted_review'
            group by l.security_id, ev.event_id, e.category""",
        (list(security_ids), ensure_utc(as_of, "as_of").to_pydatetime()),
    ).fetchall()
    return pd.DataFrame([dict(r) for r in rows], columns=["security_id", "event_id", "known_at", "category"])


# ---------------------------------------------------------------- evf-0.2: typed timing (OQ-86)
def _ns(x: Any) -> np.ndarray:
    """UTC timestamps -> int64 nanoseconds (whatever unit pandas stored them in)."""
    return np.asarray(pd.to_datetime(pd.Series(x), utc=True).dt.as_unit("ns").astype("int64").to_numpy())


def _tcfg() -> dict[str, Any]:
    return dict(load("train_candidates")["typed_event_features"])


def typed_names() -> list[str]:
    return list(_tcfg()["names"])


def peer_basket_of(security_id: str) -> str:
    """The peer basket built for the security's tier (config/benchmarks.yaml peer_baskets, build_for_tiers): batch3
    rows read megacap_peer_v1 (OQ-92); everything else keeps `peers_from` (semis_peer_v1)."""
    bm = load("benchmarks")
    own = security_id.removeprefix("sec_").upper()
    tier = next((s["tier"] for s in load("universe")["securities"] if s["ticker"].upper() == own), None)
    for name in bm.get("peer_baskets", []):
        b = bm[name]
        targets = [*b["constituents"], *b.get("extra_targets", [])]
        if tier in b["build_for_tiers"] and own in [c.upper() for c in targets]:
            return str(name)
    return str(_tcfg()["peers_from"])


def peers_of(security_id: str) -> list[str]:
    """The row's basket peers (benchmark constituents without itself), as security ids."""
    cons = load("benchmarks")[peer_basket_of(security_id)]["constituents"]
    own = security_id.removeprefix("sec_").upper()
    return [f"sec_{c.lower()}" for c in cons if c.upper() != own]


def _closes_back(days: Sequence[Any], n: int) -> dict[Any, pd.Timestamp]:
    """{session_date: close time of the session n sessions before it}."""
    from sr.calendar import get_calendar

    cal = get_calendar()
    uniq = sorted(set(days))
    if not uniq:
        return {}
    first = pd.Timestamp(uniq[0]) - pd.Timedelta(days=10 + 3 * n)
    sess = cal.open_sessions(first.date(), uniq[-1])
    idx = {s.session_date: i for i, s in enumerate(sess)}
    out = {}
    for d in uniq:
        i = idx[d] - n
        c = sess[i].close_at if i >= 0 else None
        out[d] = pd.Timestamp(c) if c is not None else pd.Timestamp.min.tz_localize("UTC")
    return out


def _count_in(known: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Per row: events with lo < known_at <= hi (known sorted, int64 ns)."""
    return np.searchsorted(known, hi, side="right") - np.searchsorted(known, lo, side="right")


def add_typed_event_features(
    frame: pd.DataFrame, times: pd.DataFrame | None, at_col: str = "sample_ts"
) -> pd.DataFrame:
    """evf-0.2 columns, point in time per row (only events with known_at <= the row's own time count):
      event_earn_first_session       1 if the security's earnings release became known after the previous session's
                                     close (this is the first session to trade on it)
      event_earn_recent_3s           1 if known after the close `recent_sessions` sessions back
      event_earn_gap                 event_earn_first_session × overnight_gap_pct (the market's first verdict)
      event_peer_earn_first_session  how many basket peers are in their first session after a release
      event_peer_earn_recent_3s      how many basket peers released within the recent sessions
      event_other_24h                the security's other events / filings known within `other_hours`
    `times`: (security_id, known_at, category); without a category column every event counts as other."""
    c = _tcfg()
    out = frame.copy()
    n = len(out)
    t = pd.to_datetime(out[at_col], utc=True)
    days = (
        list(out["session_date"])
        if "session_date" in out
        else [x.tz_convert("America/New_York").date() for x in t]
    )
    prev = _closes_back(days, 1)
    back = _closes_back(days, int(c["recent_sessions"]))
    t_ns = _ns(t.to_numpy())
    prev_ns = np.array([prev[d].value for d in days], dtype="int64")
    back_ns = np.array([back[d].value for d in days], dtype="int64")
    other_ns = t_ns - int(float(c["other_hours"]) * 3600 * 1e9)
    tm = times if times is not None else pd.DataFrame(columns=["security_id", "known_at", "category"])
    cat = tm["category"] if "category" in tm else pd.Series(["other"] * len(tm), index=tm.index)
    kn = pd.to_datetime(tm["known_at"], utc=True)
    by: dict[tuple[str, bool], np.ndarray] = {}
    for (sec, is_earn), g in pd.DataFrame(
        {
            "s": tm["security_id"].astype(str).to_numpy(),
            "e": (cat.astype(str) == "earnings").to_numpy(),
            "k": _ns(kn.to_numpy()),
        }
    ).groupby(["s", "e"]):
        by[(str(sec), bool(is_earn))] = np.sort(g["k"].to_numpy())
    empty = np.array([], dtype="int64")
    first = np.zeros(n)
    recent = np.zeros(n)
    peer_first = np.zeros(n)
    peer_recent = np.zeros(n)
    other = np.zeros(n)
    secs = out["security_id"].astype(str).to_numpy()
    for sec in np.unique(secs):
        m = secs == sec
        own = by.get((sec, True), empty)
        first[m] = _count_in(own, prev_ns[m], t_ns[m]) > 0
        recent[m] = _count_in(own, back_ns[m], t_ns[m]) > 0
        other[m] = _count_in(by.get((sec, False), empty), other_ns[m], t_ns[m])
        for p in peers_of(sec):
            pk = by.get((p, True), empty)
            peer_first[m] += _count_in(pk, prev_ns[m], t_ns[m]) > 0
            peer_recent[m] += _count_in(pk, back_ns[m], t_ns[m]) > 0
    gap = (
        out["f_overnight_gap_pct"].astype(float).to_numpy()
        if "f_overnight_gap_pct" in out
        else np.full(n, np.nan)
    )
    out["f_event_earn_first_session"] = first
    out["f_event_earn_recent_3s"] = recent
    out["f_event_earn_gap"] = np.where(first > 0, gap, 0.0)
    out["f_event_peer_earn_first_session"] = peer_first
    out["f_event_peer_earn_recent_3s"] = peer_recent
    out["f_event_other_24h"] = other
    return out


def add_event_features(frame: pd.DataFrame, times: pd.DataFrame, at_col: str = "sample_ts") -> pd.DataFrame:
    """Adds f_<name> columns: for each row only the events known by that row's own time are used (the same values
    as event_features() row by row, computed with sorted arrays)."""
    cfg = _cfg()
    out = frame.copy()
    n = len(out)
    none_min = float(cfg["none_minutes"])
    t_ns = _ns(out[at_col].to_numpy())
    win_ns = t_ns - int(float(cfg["active_hours"]) * 3600 * 1e9)
    active, since_log, count = np.zeros(n), np.full(n, math.log1p(none_min)), np.zeros(n)
    secs = out["security_id"].astype(str).to_numpy()
    groups = (
        {str(s): np.sort(_ns(g["known_at"].to_numpy()))
         for s, g in times.groupby("security_id")}
        if len(times) else {}
    )  # fmt: skip
    for sec, k in groups.items():
        m = secs == sec
        if not m.any():
            continue
        upto = np.searchsorted(k, t_ns[m], side="right")  # events known at or before the row's time
        recent = upto - np.searchsorted(k, win_ns[m], side="right")
        last = np.where(upto > 0, k[np.maximum(upto - 1, 0)], 0)
        since = np.where(upto > 0, (t_ns[m] - last) / 60e9, none_min)
        active[m] = (recent > 0).astype(float)
        count[m] = recent
        since_log[m] = np.log1p(np.clip(since, 0.0, none_min))
    out["f_event_active"] = active
    out["f_event_log_minutes_since"] = since_log
    out["f_event_count_72h"] = count
    return out
