"""Mid-horizon features hz-0.1 (DP 5.05; config/horizon.yaml features; OQ-75).

For a forecast published at the 16:30 slot of session D, every input is data available by then: daily bars up to D
(the D bar is available `bars_available_after_close_min` after the close), fundamentals filed by then (point in
time, sr.horizon.fundamentals), events first known by then (sr.features.event_feats.event_times, which already
excludes evidence held for compliance review). Valuation stays out until a licensed source exists (D-16).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.calendar.calendar import et_to_utc
from sr.config import load
from sr.horizon.fundamentals import fundamental_features
from sr.timeguard import assert_not_after, ensure_utc


def names() -> list[str]:
    return list(load("horizon")["features"]["names"])


def publish_at(session_date: Any) -> datetime:
    slot = load("horizon")["schedule"]["extra_slots"][0]["time_et"]
    h, m = slot.split(":")
    return et_to_utc(session_date, time(int(h), int(m)))


def bar_features(
    idx: pd.DataFrame, day_ret: pd.DataFrame, security_id: str, weights: dict[str, float]
) -> pd.DataFrame:
    """Per session D (index of `idx`): the bar-based features using bars up to and including D."""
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
