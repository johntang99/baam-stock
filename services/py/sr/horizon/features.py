"""Mid-horizon features hz-0.1 (DP 5.05; config/horizon.yaml features; OQ-75).

For a forecast published at the 16:30 slot of session D, every input is data available by then: daily bars up to D
(the D bar is available `bars_available_after_close_min` after the close), fundamentals filed by then (point in
time, sr.horizon.fundamentals), events first known by then (sr.features.event_feats.event_times, which already
excludes evidence held for compliance review). Valuation stays out until a licensed source exists (D-16).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any, cast

import numpy as np
import pandas as pd

from sr.calendar.calendar import et_to_utc
from sr.config import load
from sr.horizon.fundamentals import fundamental_features
from sr.timeguard import assert_not_after, ensure_utc


def names(feature_set: str | None = None) -> list[str]:
    """hz-0.1 (config `features.names`) or a configured extension (`feature_sets`, e.g. hz-0.2, OQ-87)."""
    c = load("horizon")
    base = list(c["features"]["names"])
    if feature_set in (None, c["features"]["feature_set_version"]):
        return base
    fs = c["feature_sets"][feature_set]
    return [n for n in base if n not in fs.get("drop", [])] + list(fs.get("add", []))


def earnings_features(
    sessions: pd.Index, rel_day: pd.Series, security_id: str, times: pd.DataFrame, feature_set: str = "hz-0.2"
) -> pd.DataFrame:
    """Per origin session D (16:30 forecast): earnings timing from releases KNOWN by D's publish time (OQ-87).
    `rel_day`: the security's daily relative return in pp (index = session dates). `times`: (security_id, known_at,
    category) for the security and its basket peers (sr.evidence.filings.event_times_from_calendar)."""
    from sr.calendar import get_calendar
    from sr.features.event_feats import peers_of

    fs = load("horizon")["feature_sets"][feature_set]
    react_n, cap, peer_n = int(fs["reaction_sessions"]), int(fs["cap_sessions"]), int(fs["peer_sessions"])
    cal = get_calendar()
    days = list(sessions)
    closes = {d: pd.Timestamp(cast(datetime, cal.session(d).close_at)) for d in days}
    earn = times[times["category"].astype(str) == "earnings"] if len(times) else times

    def known(sid: str) -> np.ndarray:
        if not len(earn):
            return np.array([], dtype="int64")
        k = pd.to_datetime(earn.loc[earn["security_id"] == sid, "known_at"], utc=True)
        return np.sort(k.dt.as_unit("ns").astype("int64").to_numpy())

    own = known(security_id)
    peers = [known(p) for p in peers_of(security_id)]
    close_ns = np.array([closes[d].value for d in days], dtype="int64")
    rows = []
    for i, d in enumerate(days):
        pub = pd.Timestamp(publish_at(d)).value
        j = np.searchsorted(own, pub, side="right")  # releases known by the forecast
        reaction, since, tonight = 0.0, float(cap), 0.0
        if j > 0:
            k = own[j - 1]
            if k > close_ns[i]:
                tonight = 1.0  # after D's close: the first session to trade on it is D+1
            else:
                s = int(np.searchsorted(close_ns, k, side="left"))  # first session whose close is at/after k
                since = float(min(i - s, cap))
                if i - s <= react_n:
                    r = rel_day.get(days[s])
                    reaction = 0.0 if r is None or pd.isna(r) else float(r)
        lo = close_ns[i - peer_n] if i >= peer_n else np.iinfo("int64").min
        npeer = float(sum(int(np.searchsorted(p, pub, side="right") - np.searchsorted(p, lo, side="right") > 0)
                          for p in peers))  # fmt: skip
        rows.append({"f_earn_reaction_pp": reaction, "f_earn_sessions_since": since, "f_earn_tonight": tonight,
                     "f_peer_earn_5s": npeer})  # fmt: skip
    return pd.DataFrame(rows, index=sessions)


def publish_at(session_date: Any) -> datetime:
    slot = load("horizon")["schedule"]["extra_slots"][0]["time_et"]
    h, m = slot.split(":")
    return et_to_utc(session_date, time(int(h), int(m)))


def bar_features(
    idx: pd.DataFrame,
    day_ret: pd.DataFrame,
    security_id: str,
    weights: dict[str, float],
    earnings_times: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Per session D (index of `idx`): the bar-based features using bars up to and including D; with
    `earnings_times` also the hz-0.2 earnings columns (earnings_features)."""
    w = pd.Series(weights) / sum(weights.values())
    cols = [c for c in w.index if c in idx.columns]
    basket_ret = (day_ret[cols] * w[cols]).sum(axis=1, min_count=len(cols))
    basket_idx = (1 + basket_ret.fillna(0)).cumprod()
    s = idx[security_id]
    out = pd.DataFrame(index=idx.index)
    for k in (1, 5, 20, 60):
        out[f"f_rel_mom_{k}d"] = ((s / s.shift(k) - 1) - (basket_idx / basket_idx.shift(k) - 1)) * 100
    rel_day = (day_ret[security_id] - basket_ret) * 100
    out["f_rel_vol_20d"] = rel_day.rolling(20).std()
    out["f_own_vol_20d"] = (day_ret[security_id] * 100).rolling(20).std()
    out["f_basket_mom_20d"] = (basket_idx / basket_idx.shift(20) - 1) * 100
    out["f_dist_high_60d"] = (s / s.rolling(60).max() - 1) * 100
    if earnings_times is not None:
        out = out.join(earnings_features(out.index, rel_day, security_id, earnings_times))
    return out


def row_features(
    security_id: str,
    as_of: datetime,
    facts: pd.DataFrame,
    event_times: pd.DataFrame | None,
) -> dict[str, float]:
    """Fundamentals and events known by `as_of` (handing in anything later raises)."""
    t = ensure_utc(as_of, "as_of")
    f = facts[pd.to_datetime(facts["available_at"], utc=True) <= t] if len(facts) else facts
    out = {f"f_{k}": v for k, v in fundamental_features(f, security_id, t.to_pydatetime()).items()}
    n = 0.0
    if event_times is not None and len(event_times):
        ev = event_times[event_times["security_id"] == security_id]
        known = pd.to_datetime(ev["known_at"], utc=True)
        known = known[known <= t]
        assert_not_after(known, t, "event known_at")
        n = float(((known > t - timedelta(days=7)) & (known <= t)).sum())
    out["f_event_count_5d"] = n
    return out


def design_names() -> list[str]:
    return names()


def as_matrix(frame: pd.DataFrame) -> np.ndarray:
    return frame.reindex(columns=[f"f_{n}" for n in names()]).astype(float).to_numpy()
