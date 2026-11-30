"""Mid-horizon windows, labels and sigma (contract-1.0 close_1d / close_5d / close_20d; DP 5.04; AC-62; OQ-75).

Window of a forecast published at T: start = the first official close strictly after T; end = the k-th official
close after the start (half days and holidays come from the calendar). Relative return (pp) = the security's
total-return change minus the basket's weighted total-return change over [start close, end close] (D-08 weights).
sigma-h-0.1: zero-mean EWMA of realised k-session relative returns of windows that ENDED by as_of (a window ending
later raises LookaheadError), half-life `half_life_sessions`; threshold = k_thr x sigma (D-09 structure).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.calendar import get_calendar
from sr.calendar.calendar import Session
from sr.config import load
from sr.labels.thresholds import classify
from sr.timeguard import assert_not_after, ensure_utc


def cfg() -> dict[str, Any]:
    return dict(load("horizon"))


def sessions_of(target_id: str) -> int:
    return int(next(t for t in cfg()["targets"] if t["target_id"] == target_id)["sessions"])


@dataclass(frozen=True)
class Window:
    start: Session
    end: Session

    @property
    def start_at(self) -> datetime:
        assert self.start.close_at is not None
        return self.start.close_at

    @property
    def end_at(self) -> datetime:
        assert self.end.close_at is not None
        return self.end.close_at


def _next_open(d: date) -> Session:
    cal = get_calendar()
    x = d + timedelta(days=1)
    for _ in range(30):
        s = cal.session(x)
        if s.is_open:
            return s
        x += timedelta(days=1)
    raise RuntimeError(f"no open session within 30 days after {d}")


def window_for(published_at: datetime, sessions: int) -> Window:
    """First official close strictly after publication, then `sessions` closes later."""
    cal = get_calendar()
    pub = ensure_utc(published_at, "published_at").to_pydatetime()
    s = cal.session_for_instant(pub)
    start = s if s.is_open and s.close_at is not None and s.close_at > pub else _next_open(s.session_date)
    end = start
    for _ in range(sessions):
        end = _next_open(end.session_date)
    return Window(start, end)


def index_table(bars: pd.DataFrame) -> pd.DataFrame:
    """session_date x security_id total-return index (bars from sr.horizon.bars.with_index)."""
    return bars.pivot(index="session_date", columns="security_id", values="tr_index").sort_index()


def relative_pp(
    idx: pd.DataFrame, security_id: str, weights: dict[str, float], start: date, end: date
) -> tuple[float, float, float] | None:
    """(stock %, basket %, relative pp) over [start, end]; None when any needed bar is missing."""
    need = [security_id, *weights]
    if start not in idx.index or end not in idx.index or any(c not in idx.columns for c in need):
        return None
    a = dict(zip(need, idx.loc[start, need].to_numpy(dtype=float).tolist(), strict=True))
    b = dict(zip(need, idx.loc[end, need].to_numpy(dtype=float).tolist(), strict=True))
    if any(math.isnan(v) for v in [*a.values(), *b.values()]):
        return None
    stock = (b[security_id] / a[security_id] - 1) * 100
    basket = sum(wt * (b[c] / a[c] - 1) for c, wt in weights.items()) / sum(weights.values()) * 100
    return stock, basket, stock - basket


def realised(idx: pd.DataFrame, security_id: str, weights: dict[str, float], sessions: int) -> pd.DataFrame:
    """Every origin session D: the window D+1 close -> D+1+k close (what a 16:30 forecast on D settles on)."""
    days = list(idx.index)
    cal = get_calendar()
    out = []
    for i, d in enumerate(days):
        if i + 1 + sessions >= len(days):
            break
        start, end = days[i + 1], days[i + 1 + sessions]
        r = relative_pp(idx, security_id, weights, start, end)
        close = cal.session(end).close_at
        out.append({"origin": d, "start": start, "end": end, "end_at": close,
                    "relative_pp": None if r is None else r[2]})  # fmt: skip
    return pd.DataFrame(out, columns=["origin", "start", "end", "end_at", "relative_pp"])


@dataclass(frozen=True)
class SigmaH:
    sigma_hat_pp: float | None
    n_obs: int
    sigma_model_version: str


def sigma_h(history: pd.DataFrame, as_of: datetime, sessions: int) -> SigmaH:
    """history: realised windows (end_at, relative_pp) of the same security and horizon, all ended by as_of."""
    c = cfg()["sigma"]
    h = history.dropna(subset=["relative_pp"])
    if len(h):
        assert_not_after(pd.to_datetime(h["end_at"], utc=True), as_of, "sigma-h history (window end)")
    h = h.sort_values("end_at").tail(int(c["lookback_sessions"]))
    if len(h) < int(c["min_obs"]):
        return SigmaH(None, len(h), str(c["sigma_model_version"]))
    age = np.arange(len(h))[::-1]
    w = 0.5 ** (age / float(c["half_life_sessions"]))
    r = h["relative_pp"].to_numpy(dtype=float)
    return SigmaH(float(math.sqrt((w * r**2).sum() / w.sum())), len(h), str(c["sigma_model_version"]))


def label(relative: float, sigma_hat_pp: float) -> tuple[str, float]:
    thr = float(cfg()["threshold"]["k"]) * sigma_hat_pp
    return classify(relative, thr), thr
