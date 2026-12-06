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


def releases_known(
    times: pd.DataFrame, security_id: str, as_of: pd.Timestamp, min_gap_days: int
) -> list[pd.Timestamp]:
    """The security's earnings releases known by `as_of`, one per quarter: a release within `min_gap_days` of the
    previous one (an amended or second 2.02 filing, e.g. TSLA) is dropped."""
    if not len(times):
        return []
    e = times[(times["security_id"] == security_id) & (times["category"].astype(str) == "earnings")]
    k = pd.to_datetime(e["known_at"], utc=True)
    out: list[pd.Timestamp] = []
    for t in sorted(k[k <= as_of]):
        if not out or (t - out[-1]).days >= min_gap_days:
            out.append(t)
    return out


def expected_release(known: list[pd.Timestamp], as_of: pd.Timestamp) -> pd.Timestamp | None:
    """Point-in-time guess of the NEXT release from releases known by `as_of` (OQ-99): the same quarter a year
    earlier + 364 days (companies keep their weekday and cadence) when 4 are known, else the latest + 91 days.
    Never earlier than `as_of` + 1 day; None with no release known."""
    if not known:
        return None
    guess = known[-4] + pd.Timedelta(days=364) if len(known) >= 4 else known[-1] + pd.Timedelta(days=91)
    if guess - known[-1] < pd.Timedelta(days=45):  # the year-ago anchor points at the release already out
        guess = known[-1] + pd.Timedelta(days=91)
    return max(guess, as_of + pd.Timedelta(days=1))


def expected_earnings_features(
    sessions: pd.Index, security_id: str, times: pd.DataFrame, horizon_sessions: int
) -> pd.DataFrame:
    """Per origin session D (16:30 forecast) and a k-session window (D+1 close -> D+1+k close, so reactions on the
    sessions D+2 .. D+1+k move it): whether the NEXT own earnings release, as expected from releases known by D's
    publish time (expected_release), falls in that window (OQ-99).
      f_earn_exp_in_window  1 if [expected - tol, expected + tol + 1 day] meets (D+1 session date, D+1+k date]
      f_earn_exp_days       calendar days from D to the expected release (capped at `cap_days`; cap when unknown)
    `times`: (security_id, known_at, category) as for earnings_features. Uses nothing known after the publish time."""
    from sr.horizon.labels import _next_open

    fs = load("horizon")["expected_earnings"]
    tol, gap, cap = int(fs["tolerance_days"]), int(fs["min_gap_days"]), float(fs["cap_days"])
    rows = []
    for d in sessions:
        pub = pd.Timestamp(publish_at(d))
        known = releases_known(times, security_id, pub, gap)
        if known:
            assert_not_after(pd.Series(known), pub.to_pydatetime(), "earnings known_at")
        exp = expected_release(known, pub)
        flag, days = 0.0, cap
        if exp is not None:
            start = _next_open(d).session_date
            end = start
            for _ in range(horizon_sessions):
                end = _next_open(end).session_date
            lo = (exp - pd.Timedelta(days=tol)).date()
            hi = (exp + pd.Timedelta(days=tol + 1)).date()
            flag = float(lo <= end and hi > start)
            days = float(min(max((exp.date() - d).days, 0), cap))
        rows.append({"f_earn_exp_in_window": flag, "f_earn_exp_days": days})
    return pd.DataFrame(rows, index=sessions)


def short_volume_features(sessions: pd.Index, symbol: str, finra: pd.DataFrame) -> pd.DataFrame:
    """Per origin session D (16:30 forecast): FINRA off-exchange short-volume ratio (short / total) from rows
    AVAILABLE by D's publish time (OQ-102; the file for D itself is posted after 16:30, so the latest is D-1).
      f_short_ratio_5d   mean ratio of the latest 5 available sessions
      f_short_ratio_z    (that mean - mean of the 60 sessions before them) / their std (NaN with < 40 sessions)
    `finra`: sr.marketdata.providers.finra cache rows (session_date, symbol, short_volume, total_volume, available_at)."""
    f = finra[finra["symbol"] == symbol].sort_values("session_date")
    avail = pd.to_datetime(f["available_at"], utc=True).dt.as_unit("ns").astype("int64").to_numpy()
    tot = f["total_volume"].astype(float).to_numpy()
    ratio = np.where(
        tot > 0, f["short_volume"].astype(float).to_numpy() / np.where(tot > 0, tot, 1.0), np.nan
    )
    rows = []
    for d in sessions:
        pub = pd.Timestamp(publish_at(d))
        j = int(
            np.searchsorted(avail, pub.value, side="right")
        )  # rows available by the forecast (sorted by date)
        while j > 0 and avail[j - 1] > pub.value:
            j -= 1
        lvl = z = float("nan")
        if j >= 5:
            assert_not_after(
                pd.Series([pd.Timestamp(avail[j - 1], tz="UTC")]), pub.to_pydatetime(), "finra available_at"
            )
            recent = ratio[j - 5 : j]
            lvl = float(np.nanmean(recent))
            base = ratio[max(0, j - 65) : j - 5]
            base = base[np.isfinite(base)]
            if len(base) >= 40 and float(np.std(base)) > 0:
                z = (lvl - float(np.mean(base))) / float(np.std(base))
        rows.append({"f_short_ratio_5d": lvl, "f_short_ratio_z": z})
    return pd.DataFrame(rows, index=sessions)


def vix_features(sessions: pd.Index, vix: pd.DataFrame, feature_set: str = "hz-0.3") -> pd.DataFrame:
    """Per origin session D (16:30 forecast): the VIX from sessions STRICTLY BEFORE D that were available by D's publish
    time (OQ-89). `vix`: sec_vix daily bars (session_date, close, available_at). f_vix_level = the latest such close;
    f_vix_chg_5d = it minus the close `vix_change_sessions` VIX sessions earlier. Both NaN when the latest is more
    than `vix_max_stale_sessions` sessions before D (a stale feed counts as missing, never carried forward)."""
    from bisect import bisect_left

    from sr.calendar import get_calendar

    fs = load("horizon")["feature_sets"][feature_set]
    k, stale = int(fs["vix_change_sessions"]), int(fs["vix_max_stale_sessions"])
    v = vix.sort_values("session_date").reset_index(drop=True)
    days = list(v["session_date"])
    closes = v["close"].astype(float).to_numpy()
    avail = pd.to_datetime(v["available_at"], utc=True).dt.as_unit("ns").astype("int64").to_numpy()
    lo = min([*days, *sessions]) if len(days) else None
    order: dict[Any, int] = {}
    if lo is not None:
        cal_days = get_calendar().open_sessions(lo, max([*days, *sessions]))
        order = {s.session_date: n for n, s in enumerate(cal_days)}
    rows = []
    for d in sessions:
        pub = pd.Timestamp(publish_at(d))
        level = chg = float("nan")
        i = bisect_left(days, d) - 1  # the last VIX session strictly before D ...
        while i >= 0 and avail[i] > pub.value:  # ... that was available at publish time
            i -= 1
        if i >= 0 and d in order and days[i] in order and order[d] - order[days[i]] - 1 < stale:
            assert_not_after(
                pd.Series([pd.Timestamp(avail[i], tz="UTC")]), pub.to_pydatetime(), "vix available_at"
            )
            level = float(closes[i])
            if i >= k and avail[i - k] <= pub.value:
                chg = level - float(closes[i - k])
        rows.append({"f_vix_level": level, "f_vix_chg_5d": chg})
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
    vix: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Per session D (index of `idx`): the bar-based features using bars up to and including D; with
    `earnings_times` also the hz-0.2 earnings columns (earnings_features); with `vix` the hz-0.3 VIX columns."""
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
    if vix is not None and len(vix):
        out = out.join(vix_features(out.index, vix))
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
