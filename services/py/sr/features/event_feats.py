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
    """(security_id, event_id, known_at) for events known by as_of. Evidence held for compliance review
    (`restricted_review`) never counts: features and public pages exclude it (MP 附录 B; DP 3.13)."""
    rows = conn.execute(
        """select l.security_id, ev.event_id, min(ev.available_at) as known_at
             from event_evidence ev join event_security_links l on l.event_id = ev.event_id
            where l.security_id = any(%s) and ev.available_at <= %s and ev.visibility <> 'restricted_review'
            group by l.security_id, ev.event_id""",
        (list(security_ids), ensure_utc(as_of, "as_of").to_pydatetime()),
    ).fetchall()
    return pd.DataFrame([dict(r) for r in rows], columns=["security_id", "event_id", "known_at"])


def add_event_features(frame: pd.DataFrame, times: pd.DataFrame, at_col: str = "sample_ts") -> pd.DataFrame:
    """Adds f_<name> columns: for each row only the events known by that row's own time are used."""
    out = frame.copy()
    cols = {n: np.full(len(out), np.nan) for n in names()}
    by_sec: dict[str, list[pd.Timestamp]] = {}
    for sec, g in times.groupby("security_id") if len(times) else []:
        by_sec[str(sec)] = sorted(pd.to_datetime(g["known_at"], utc=True))
    for i, (sec, at) in enumerate(
        zip(out["security_id"], pd.to_datetime(out[at_col], utc=True), strict=True)
    ):
        known = [k for k in by_sec.get(str(sec), []) if k <= at]
        for n, x in event_features(known, at).items():
            cols[n][i] = x
    for n, arr in cols.items():
        out[f"f_{n}"] = arr
    return out
