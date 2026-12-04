"""vlf-0.1 relative-volume features for the intraday candidates (OQ-93; config/train_candidates.yaml volume_features).

All four compare traded volume up to the sample time with the same time of day over the previous sessions of the
SAME source (sr.marketdata.volume_1m: Nasdaq-only before 2024-07, Nasdaq Basic after), as log ratios:
  vol_rel_5m              last 5 minutes vs the median of the same 5 minutes over the prior sessions
  vol_rel_30m             last 30 minutes, same
  vol_rel_sod             session to date, same
  vol_rel_30m_vs_basket   vol_rel_30m minus the mean vol_rel_30m of the row's basket peers (same minute)
A window that would start before the open is cut at the open, for today and the prior sessions alike. Only bars that
have ENDED by the sample time are read (`volume_features` refuses a later bar). Missing (no volume history, too few
prior sessions of the same source, before the first bar of the day) -> NaN, which the models already handle.
Training and evaluation only: there is no live volume source, so inference refuses these features.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.timeguard import LookaheadError, assert_not_after, ensure_utc


def _cfg() -> dict[str, Any]:
    return dict(load("train_candidates")["volume_features"])


def names() -> list[str]:
    return list(_cfg()["names"])


def needs_volume(features: Sequence[str]) -> bool:
    return any(f.startswith("vol_rel_") for f in features)


def _ratio(today: float, base: float) -> float:
    return float(np.log((today + 1.0) / (base + 1.0)))


# ---------------------------------------------------------------- one row (reference implementation + guard)
def volume_features(
    today: pd.DataFrame, prior: Sequence[pd.DataFrame], open_at: datetime, as_of: datetime
) -> dict[str, float]:
    """One security at as_of. today: (bar_end, volume) of the session so far — every bar_end must be <= as_of;
    prior: earlier sessions of the same source, each (minute, volume) with minute = minutes from its open to the bar
    end. Returns vol_rel_5m / vol_rel_30m / vol_rel_sod (no basket term)."""
    c = _cfg()
    t = ensure_utc(as_of, "as_of")
    assert_not_after(today["bar_end"], t, "volume bar_end")
    m = int((t - ensure_utc(open_at, "open_at")).total_seconds() // 60)
    out = {"vol_rel_5m": np.nan, "vol_rel_30m": np.nan, "vol_rel_sod": np.nan}
    lb = prior[-int(c["lookback_sessions"]) :]
    if m <= 0 or len(lb) < int(c["min_sessions"]):
        return out
    mins = (
        (pd.to_datetime(today["bar_end"], utc=True) - ensure_utc(open_at)).dt.total_seconds() // 60
    ).astype(int)
    tv = pd.Series(today["volume"].to_numpy(float), index=mins.to_numpy())

    def win(v: pd.Series, w: int | None) -> float:
        lo = 0 if w is None else max(m - w, 0)
        return float(v[(v.index > lo) & (v.index <= m)].sum())

    for name, w in (
        ("vol_rel_5m", int(c["short_min"])),
        ("vol_rel_30m", int(c["window_min"])),
        ("vol_rel_sod", None),
    ):
        base = float(
            np.median(
                [win(pd.Series(p["volume"].to_numpy(float), index=p["minute"].to_numpy()), w) for p in lb]
            )
        )
        out[name] = _ratio(win(tv, w), base)
    return out


# ---------------------------------------------------------------- vectorised (dataset rows)
@cache
def _load(path: str) -> pd.DataFrame:
    return pd.read_parquet(path)


def load_cache(path: Path | None = None) -> pd.DataFrame:
    from sr.marketdata.volume_1m import cache_path

    p = path or cache_path()
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run `sr databento volume` first (OQ-93)")
    return _load(str(p))


def _matrices(v: pd.DataFrame) -> tuple[list[date], np.ndarray, list[str]]:
    """One symbol: sessions (sorted), cumulative volume C[s, m] over bars ending at minutes 1..m (C[s, 0] = 0),
    and the source of each session."""
    days = sorted(v["session_date"].unique())
    idx = {d: i for i, d in enumerate(days)}
    per = np.zeros((len(days), 391))
    per[v["session_date"].map(idx).to_numpy(), v["minute"].to_numpy(int)] = v["volume"].to_numpy(float)
    src = v.groupby("session_date")["source"].first().reindex(days).astype(str).tolist()
    return days, np.cumsum(per, axis=1), src


def _baseline(W: np.ndarray, src: list[str], lookback: int, min_n: int) -> np.ndarray:
    """B[s, m] = median of W[j, m] over the up-to-`lookback` sessions before s with the same source (NaN if fewer
    than min_n). Only earlier sessions: session s itself never enters its own baseline."""
    B = np.full_like(W, np.nan)
    s_arr = np.array(src)
    for s in range(len(W)):
        prev = np.flatnonzero(s_arr[:s] == s_arr[s])[-lookback:]
        if len(prev) >= min_n:
            B[s] = np.median(W[prev], axis=0)
    return B


@cache
def _symbol_features(
    path: str, symbol: str
) -> tuple[dict[date, int], np.ndarray, np.ndarray, np.ndarray] | None:
    """{session: row}, and the three ratio matrices R5, R30, Rsod [session, minute] for one symbol (cached)."""
    c = _cfg()
    v = _load(path)
    v = v[v["symbol"] == symbol]
    if v.empty:
        return None
    days, C, src = _matrices(v)
    lb, mn = int(c["lookback_sessions"]), int(c["min_sessions"])
    m = np.arange(391)

    def window(w: int) -> np.ndarray:
        return np.asarray(C - C[:, np.maximum(m - w, 0)])

    out = []
    for W in (window(int(c["short_min"])), window(int(c["window_min"])), C):
        B = _baseline(W, src, lb, mn)
        out.append(np.log((W + 1.0) / (B + 1.0)))
    return {d: i for i, d in enumerate(days)}, out[0], out[1], out[2]


def _lookup(path: str, symbol: str, days: pd.Series, mins: np.ndarray, k: int) -> np.ndarray:
    got = _symbol_features(path, symbol)
    res = np.full(len(days), np.nan)
    if got is None:
        return res
    idx, *mats = got
    row = days.map(idx)
    ok = row.notna().to_numpy() & (mins > 0) & (mins <= 390)
    res[ok] = mats[k][row[ok].astype(int).to_numpy(), mins[ok]]
    return res


def add_volume_features(frame: pd.DataFrame, path: Path | None = None) -> pd.DataFrame:
    """Adds f_vol_rel_* to dataset rows (security_id, session_date, sample_ts). Each row reads bars ending by its own
    sample_ts only (minute index = whole minutes since the open, floored). A session after the cache's last day
    raises: volume after the bought history is unknown, not "normal" (never silently filled)."""
    from sr.calendar import get_calendar
    from sr.features.event_feats import peers_of
    from sr.marketdata.volume_1m import cache_path

    p = str(path or cache_path())
    cache_df = load_cache(Path(p))
    f = frame.copy()
    if f.empty:
        for n in names():
            f[f"f_{n}"] = pd.Series(dtype=float)
        return f
    last = max(cache_df["session_date"])
    days = pd.Series(pd.to_datetime(f["session_date"]).dt.date.to_numpy(), index=f.index)
    if (days > last).any():
        raise ValueError(
            f"volume features: sessions after the volume cache ({last}); no live volume source (OQ-93)"
        )
    cal = get_calendar()
    opens: dict[date, pd.Timestamp] = {}
    for d in days.unique():
        o = cal.session(d).open_at
        if o is None:
            raise ValueError(f"volume features: {d} is not a trading session")
        opens[d] = pd.Timestamp(o)
    ts = pd.to_datetime(f["sample_ts"], utc=True)
    op = pd.to_datetime(days.map(opens), utc=True)
    mins = ((ts - op).dt.total_seconds() // 60).fillna(-1).astype(int).to_numpy()
    # the minute index never reaches past the sample time: bar m ends at open + m minutes <= sample_ts
    if ((op + pd.to_timedelta(np.clip(mins, 0, None), unit="m")) > ts).any():
        raise LookaheadError("volume features: a bar ending after its row's sample_ts")
    syms = f["security_id"].str.removeprefix("sec_").str.upper()
    for col in ("f_vol_rel_5m", "f_vol_rel_30m", "f_vol_rel_sod", "f_vol_rel_30m_vs_basket"):
        f[col] = np.nan
    for sec, g in f.groupby("security_id"):
        sym = str(syms[g.index[0]])
        gi = g.index
        gd, gm = days[gi], mins[f.index.get_indexer(gi)]
        for k, col in enumerate(("f_vol_rel_5m", "f_vol_rel_30m", "f_vol_rel_sod")):
            f.loc[gi, col] = _lookup(p, sym, gd, gm, k)
        peers = [x.removeprefix("sec_").upper() for x in peers_of(str(sec))]
        pm = np.vstack([_lookup(p, s, gd, gm, 1) for s in peers]) if peers else np.full((1, len(gi)), np.nan)
        n_ok = np.sum(~np.isnan(pm), axis=0)
        with np.errstate(invalid="ignore"):
            mean = np.where(
                n_ok * 2 >= max(len(peers), 1), np.nanmean(np.where(n_ok > 0, pm, 0.0), axis=0), np.nan
            )
        f.loc[gi, "f_vol_rel_30m_vs_basket"] = f.loc[gi, "f_vol_rel_30m"].to_numpy(float) - mean
    return f
