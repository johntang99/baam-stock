"""FINRA daily short volume (OQ-102). SYNTHETIC files (虚构); no network."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from sr.horizon.features import publish_at, short_volume_features
from sr.marketdata.providers.finra import available_at, fetch_day, load_cache, sync

HEAD = "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"


def fake(pages: dict[str, str]):  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def get(url: str) -> bytes | None:
        calls.append(url)
        k = url.rsplit("/", 1)[-1]
        return pages[k].encode() if k in pages else None  # missing = 403 (facility not there that day)

    return get, calls


def test_facilities_are_summed_and_missing_ones_skipped(tmp_path) -> None:  # type: ignore[no-untyped-def]
    get, calls = fake({
        "FNSQshvol20251203.txt": HEAD + "20251203|NVDA|100|1|200|Q\n20251203|ZZZZ|5|0|9|Q\n",
        "FNYXshvol20251203.txt": HEAD + "20251203|NVDA|30|0|50|N\n",
    })  # fmt: skip
    f = fetch_day(date(2025, 12, 3), ["NVDA"], get)
    assert len(calls) == 5 and list(f["symbol"]) == ["NVDA"]
    assert (
        f.iloc[0]["short_volume"] == 130
        and f.iloc[0]["total_volume"] == 250
        and f.iloc[0]["facilities"] == "FNSQ,FNYX"
    )
    assert f.iloc[0]["available_at"] == pd.Timestamp(
        available_at(date(2025, 12, 3))
    )  # 18:00 ET, after the 16:30 slot
    p = tmp_path / "sv.parquet"
    r = sync(date(2025, 12, 1), date(2025, 12, 3), ["NVDA"], get, workers=1, path=p)
    assert r["sessions_fetched"] == 1 and r["n_missing"] == 2
    get2, calls2 = fake({})
    sync(date(2025, 12, 3), date(2025, 12, 3), ["NVDA"], get2, workers=1, path=p)
    assert calls2 == []  # stored sessions are never fetched again
    assert load_cache(datetime(2025, 12, 3, 22, 0, tzinfo=UTC), p).empty  # 17:00 ET: not posted yet
    assert len(load_cache(datetime(2025, 12, 3, 23, 30, tzinfo=UTC), p)) == 1


def _rows(days: list[date], ratio: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"session_date": days, "symbol": "NVDA", "short_volume": [r * 1000 for r in ratio],
                         "total_volume": 1000.0, "available_at": [pd.Timestamp(available_at(d)) for d in days]})  # fmt: skip


def test_short_features_use_only_files_posted_before_the_forecast() -> None:
    days = list(pd.bdate_range("2026-08-03", "2026-11-27").date)
    days = [d for d in days if d not in (date(2026, 9, 7), date(2026, 11, 26))]  # Labor Day, Thanksgiving
    ratio = [0.4] * (len(days) - 1) + [0.9]
    rows = _rows(days, ratio)
    last = days[-1]
    f = short_volume_features(pd.Index([last]), "NVDA", rows)
    # the 0.9 day itself is posted at 18:00, after its 16:30 forecast: not used
    assert f.loc[last, "f_short_ratio_5d"] == pytest.approx(0.4)
    nxt = date(2026, 11, 30)
    g = short_volume_features(pd.Index([nxt]), "NVDA", rows)
    assert g.loc[nxt, "f_short_ratio_5d"] == pytest.approx((0.4 * 4 + 0.9) / 5)
    assert np.isnan(g.loc[nxt, "f_short_ratio_z"]) or g.loc[nxt, "f_short_ratio_z"] > 0
    assert pd.Timestamp(publish_at(last)) < pd.Timestamp(available_at(last))
    few = short_volume_features(pd.Index([days[3]]), "NVDA", rows)
    assert few.isna().all().all()  # fewer than 5 sessions known: missing, never imputed
