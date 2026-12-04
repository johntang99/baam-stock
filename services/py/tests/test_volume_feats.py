"""vlf-0.1 relative-volume features and the 1-minute volume cache (OQ-93). SYNTHETIC data (虚构), not market data."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sr.calendar import get_calendar
from sr.features.volume_feats import add_volume_features, volume_features
from sr.marketdata.volume_1m import bars_to_cache
from sr.timeguard import LookaheadError

PEERS = ["AMD", "AVGO", "MU", "QCOM", "TXN", "INTC", "ADI", "MRVL", "AMAT", "LRCX", "KLAC"]


def _sessions(start: date, n: int) -> list[date]:
    cal, out, d = get_calendar(), [], start
    while len(out) < n:
        s = cal.session(d)
        if s.is_open and s.status == "open":
            out.append(d)
        d += timedelta(days=1)
    return out


def _open(d: date) -> pd.Timestamp:
    return pd.Timestamp(get_calendar().session(d).open_at)


def _cache(
    days: list[date], symbols: list[str], vol: float = 100.0, source: str = "XNAS.BASIC"
) -> pd.DataFrame:
    """Synthetic (虚构) cache rows: every regular minute of every session, constant volume."""
    rows = []
    for d in days:
        o = _open(d)
        for sym in symbols:
            m = np.arange(1, 391)
            rows.append(pd.DataFrame({"session_date": d, "symbol": sym, "source": source,
                                      "bar_end": o + pd.to_timedelta(m, unit="m"), "minute": m.astype("int16"),
                                      "volume": vol}))  # fmt: skip
    return pd.concat(rows, ignore_index=True)


def _write(f: pd.DataFrame, tmp: Path, name: str) -> Path:
    p = tmp / f"{name}.parquet"
    f.to_parquet(p, index=False)
    return p


def test_bars_to_cache_keeps_regular_bars_by_end_and_adjusts_splits() -> None:
    d = _sessions(date(2025, 3, 10), 1)[0]
    o = _open(d)
    raw = pd.DataFrame({
        "ts_event": [o - pd.Timedelta(minutes=1), o, o + pd.Timedelta(minutes=389), o + pd.Timedelta(minutes=390)],
        "symbol": ["NVDA"] * 4, "volume": [5, 10, 20, 30]})  # fmt: skip
    c = bars_to_cache(raw, "XNAS.BASIC", {"NVDA": [(d + timedelta(days=1), 10.0)]})
    assert c["minute"].tolist() == [1, 390]  # pre-open and post-close bars dropped; minute = bar END
    assert (c["bar_end"] == [o + pd.Timedelta(minutes=1), o + pd.Timedelta(minutes=390)]).all()
    assert c["volume"].tolist() == [100.0, 200.0]  # a split after this day: pre-split shares x ratio


def test_scalar_refuses_a_bar_after_as_of() -> None:
    d = _sessions(date(2025, 3, 10), 1)[0]
    o = _open(d)
    today = pd.DataFrame(
        {"bar_end": [o + pd.Timedelta(minutes=k) for k in (1, 2, 3)], "volume": [1.0, 1.0, 1.0]}
    )
    with pytest.raises(LookaheadError):
        volume_features(today, [], o, o + pd.Timedelta(minutes=2))


def test_scalar_ratios() -> None:
    days = _sessions(date(2025, 3, 3), 16)
    c = _cache(days, ["NVDA"])
    prior = [g[["minute", "volume"]] for _, g in c[c["session_date"] < days[-1]].groupby("session_date")]
    o = _open(days[-1])
    t = o + pd.Timedelta(minutes=45)
    today = c[(c["session_date"] == days[-1]) & (c["bar_end"] <= t)][["bar_end", "volume"]].copy()
    today.loc[today["bar_end"] > t - pd.Timedelta(minutes=5), "volume"] = 300.0  # last 5 minutes: 3x
    f = volume_features(today, prior, o, t)
    assert f["vol_rel_5m"] == pytest.approx(np.log((1500 + 1) / (500 + 1)))
    assert f["vol_rel_30m"] == pytest.approx(np.log((3000 + 1000 + 1) / (3000 + 1)))
    assert f["vol_rel_sod"] == pytest.approx(np.log((4500 + 1000 + 1) / (4500 + 1)))
    assert np.isnan(volume_features(today, prior[:9], o, t)["vol_rel_30m"])  # fewer than min_sessions


def test_vectorised_matches_scalar_and_ignores_later_bars(tmp_path: Path) -> None:
    days = _sessions(date(2025, 3, 3), 25)
    rng = np.random.default_rng(7)
    c = _cache(days, ["NVDA", *PEERS])
    c["volume"] = rng.integers(50, 500, len(c)).astype(float)
    p = _write(c, tmp_path, "a")
    last = days[-1]
    o = _open(last)
    ts = [o + pd.Timedelta(minutes=m) for m in (5, 30, 95, 210)] + [o + pd.Timedelta(minutes=61, seconds=30)]
    rows = pd.DataFrame({"security_id": "sec_nvda", "session_date": last, "sample_ts": ts})
    got = add_volume_features(rows, p)
    nv = c[c["symbol"] == "NVDA"]
    prior = [g[["minute", "volume"]] for _, g in nv[nv["session_date"] < last].groupby("session_date")]
    for i, t in enumerate(ts):
        t_floor = o + pd.Timedelta(minutes=int((t - o).total_seconds() // 60))
        today = nv[(nv["session_date"] == last) & (nv["bar_end"] <= t_floor)][["bar_end", "volume"]]
        ref = volume_features(today, prior, o, t)
        for k in ("vol_rel_5m", "vol_rel_30m", "vol_rel_sod"):
            assert got[f"f_{k}"].iloc[i] == pytest.approx(ref[k])
    assert got["f_vol_rel_30m_vs_basket"].notna().all()
    # change every bar after each row's sample time: the features must not move (no lookahead)
    later = c.copy()
    later.loc[(later["session_date"] == last) & (later["bar_end"] > ts[0]), "volume"] *= 50
    again = add_volume_features(rows.iloc[[0]], _write(later, tmp_path, "b"))
    for k in ("f_vol_rel_5m", "f_vol_rel_30m", "f_vol_rel_sod", "f_vol_rel_30m_vs_basket"):
        assert again[k].iloc[0] == pytest.approx(got[k].iloc[0])


def test_other_source_never_enters_the_baseline(tmp_path: Path) -> None:
    days = _sessions(date(2025, 3, 3), 16)
    c = pd.concat([_cache(days[:12], ["NVDA"], 100.0, "XNAS.ITCH"), _cache(days[12:], ["NVDA"], 400.0)])
    rows = pd.DataFrame({"security_id": "sec_nvda", "session_date": [days[12], days[-1]],
                         "sample_ts": [_open(days[12]) + pd.Timedelta(minutes=60), _open(days[-1]) + pd.Timedelta(minutes=60)]})  # fmt: skip
    got = add_volume_features(rows, _write(c, tmp_path, "c"))
    assert got["f_vol_rel_30m"].isna().all()  # only 0 / 3 prior sessions of XNAS.BASIC: not a 4x surge
    assert got["f_vol_rel_30m_vs_basket"].isna().all()  # no peers in the cache


def test_refuses_sessions_after_the_cache(tmp_path: Path) -> None:
    days = _sessions(date(2025, 3, 3), 12)
    p = _write(_cache(days[:11], ["NVDA"]), tmp_path, "d")
    rows = pd.DataFrame({"security_id": "sec_nvda", "session_date": [days[-1]],
                         "sample_ts": [_open(days[-1]) + pd.Timedelta(minutes=60)]})  # fmt: skip
    with pytest.raises(ValueError, match="after the volume cache"):
        add_volume_features(rows, p)
