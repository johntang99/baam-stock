"""Visibility slices (D-33 v2: 证券 × 时段 × 有无新闻; DP 3.10; config/gates/audience-0.1.yaml; OQ-74).

A slice key is `<security_id>|<time bucket>|<news|no_news>`:
- time bucket: the ET time the forecast's window starts (a forecast published before the open starts at 09:30);
- news: an event for the security was known within `event_features.active_hours` before the forecast
  (the same `event_active` flag the event features use, so training rows and live forecasts get the same key).
The key of a published forecast is stored in `predictions.audience_slice` when it is written; the database shows
a viewer a sliced target only when that key is one of the deployment's passing slices.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time
from typing import Any

import pandas as pd

from sr.calendar.calendar import ET
from sr.config import load
from sr.features.event_feats import event_features
from sr.timeguard import ensure_utc


def cfg() -> dict[str, Any]:
    return dict(load("gates/audience-0.1"))


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def time_bucket(at: datetime | pd.Timestamp) -> str:
    """Bucket of the window start: published before the first bucket -> the first bucket; after the last -> last."""
    buckets = cfg()["slices"]["time_buckets"]
    t = ensure_utc(at, "at").tz_convert(ET).time()
    for b in buckets:
        if _hhmm(b["from"]) <= t < _hhmm(b["to"]):
            return str(b["id"])
    return str(buckets[0]["id"]) if t < _hhmm(buckets[0]["from"]) else str(buckets[-1]["id"])


def slice_key(security_id: str, at: datetime | pd.Timestamp, has_news: bool) -> str:
    return f"{security_id}|{time_bucket(at)}|{'news' if has_news else 'no_news'}"


def has_news(known_at: Sequence[datetime | pd.Timestamp], at: datetime | pd.Timestamp) -> bool:
    """`known_at`: when each of the security's events became known; only those known by `at` count."""
    t = ensure_utc(at, "at")
    return bool(event_features([k for k in known_at if ensure_utc(k, "known_at") <= t], t)["event_active"])


def slice_for(security_id: str, at: datetime | pd.Timestamp, event_times: pd.DataFrame | None) -> str:
    known: list[Any] = []
    if event_times is not None and len(event_times):
        known = list(event_times.loc[event_times["security_id"] == security_id, "known_at"])
    return slice_key(security_id, at, has_news(known, at))


def parse(key: str) -> dict[str, str]:
    sec, bucket, news = key.split("|")
    return {"security_id": sec, "time_bucket": bucket, "news": news}
