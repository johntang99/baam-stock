"""Dataset version comparison (DP 3.01; DC training_dataset_diffs, contract-0.7.8; MP §2.2 数据快照对比; OQ-72).

Rows are matched on (security_id, sample_ts). For two versions A (base) -> B:
  added       in B only                       removed     in A only
  filtered    kept in A, excluded in B        unfiltered  excluded in A, kept in B
  corrected   kept in both, but the label, the realised return or any input feature differs
  unchanged   everything else (kept in both with the same values, or excluded in both)
`by_reason` counts exclusions per reason in A and in B and how many rows a reason newly filtered. The comparison is
stored once per pair (append-only); asking again returns the stored one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from sr.db import Conn, jsonb
from sr.ids import new_id
from sr.train.train import load_dataset

KEY = ["security_id", "sample_ts"]
VALUE_COLS = ["label", "relative_return_pp", "label_value", "threshold_pp"]
MAX_SAMPLES = 50
TOL = 1e-9


@dataclass(frozen=True)
class DatasetDiff:
    diff_id: str
    counts: dict[str, int]
    by_reason: dict[str, dict[str, int]]
    split_changes: dict[str, dict[str, str]]
    samples: list[dict[str, Any]]
    reused: bool = False


def _norm(f: pd.DataFrame) -> pd.DataFrame:
    g = f.copy()
    g["sample_ts"] = pd.to_datetime(g["sample_ts"], utc=True)
    return g.drop_duplicates(KEY).set_index(KEY)


def _differs(a: Any, b: Any) -> bool:
    na, nb = (
        a is None or (isinstance(a, float) and np.isnan(a)),
        b is None or (isinstance(b, float) and np.isnan(b)),
    )
    if na or nb:
        return na != nb
    if isinstance(a, (int, float, np.number)) and isinstance(b, (int, float, np.number)):
        return abs(float(a) - float(b)) > TOL
    return bool(a != b)


def _reason(x: Any) -> str | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else str(x)


def diff_frames(
    a: pd.DataFrame, b: pd.DataFrame
) -> tuple[dict[str, int], dict[str, dict[str, int]], list[dict[str, Any]]]:
    A, B = _norm(a), _norm(b)
    ka, kb = set(A.index), set(B.index)
    cols = sorted(
        {c for c in [*A.columns, *B.columns] if c in VALUE_COLS or c.startswith("f_")}
        & set(A.columns)
        & set(B.columns)
    )
    counts = dict.fromkeys(["added", "removed", "corrected", "filtered", "unfiltered", "unchanged"], 0)
    samples: list[dict[str, Any]] = []

    def sample(kind: str, k: tuple[Any, ...], **extra: Any) -> None:
        if len(samples) < MAX_SAMPLES:
            samples.append(
                {"kind": kind, "security_id": k[0], "sample_ts": pd.Timestamp(k[1]).isoformat(), **extra}
            )

    for k in sorted(kb - ka):
        counts["added"] += 1
        sample("added", k, exclusion=B.at[k, "exclusion"] if "exclusion" in B else None)
    for k in sorted(ka - kb):
        counts["removed"] += 1
        sample("removed", k)
    newly: dict[str, int] = {}
    for k in sorted(ka & kb):
        ea, eb = _reason(A.at[k, "exclusion"]), _reason(B.at[k, "exclusion"])
        if ea is None and eb is not None:
            counts["filtered"] += 1
            newly[str(eb)] = newly.get(str(eb), 0) + 1
            sample("filtered", k, reason=eb)
        elif ea is not None and eb is None:
            counts["unfiltered"] += 1
            sample("unfiltered", k, reason=ea)
        elif ea is None and eb is None:
            changed = [c for c in cols if _differs(A.at[k, c], B.at[k, c])]
            if changed:
                counts["corrected"] += 1
                sample("corrected", k, fields=changed[:10])
            else:
                counts["unchanged"] += 1
        else:
            counts["unchanged"] += 1
    reasons = sorted({*A["exclusion"].dropna().astype(str), *B["exclusion"].dropna().astype(str)})
    by_reason = {
        r: {
            "base": int((A["exclusion"] == r).sum()),
            "new": int((B["exclusion"] == r).sum()),
            "newly_filtered": newly.get(r, 0),
        }
        for r in reasons
    }
    return counts, by_reason, samples


def split_changes(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    def span(s: dict[str, Any]) -> str:
        return f"{s['start']}..{s['end']}"

    sa, sb = {s["name"]: span(s) for s in a}, {s["name"]: span(s) for s in b}
    return {
        n: {"from": sa.get(n, "—"), "to": sb.get(n, "—")}
        for n in sorted({*sa, *sb})
        if sa.get(n) != sb.get(n)
    }


def diff_datasets(conn: Conn, base_id: str, new_id_: str, now: datetime | None = None) -> DatasetDiff:
    have = conn.execute(
        "select * from training_dataset_diffs where base_dataset_version_id = %s and dataset_version_id = %s",
        (base_id, new_id_),
    ).fetchone()
    if have is not None:
        return DatasetDiff(
            have["diff_id"], have["counts"], have["by_reason"], have["split_changes"], have["samples"], True
        )
    ra, fa = load_dataset(conn, base_id)
    rb, fb = load_dataset(conn, new_id_)
    if ra["target_id"] != rb["target_id"]:
        raise ValueError(f"{base_id} is {ra['target_id']} but {new_id_} is {rb['target_id']}")
    counts, by_reason, samples = diff_frames(fa, fb)
    sc = split_changes(ra["splits"], rb["splits"])
    did = new_id("dsd")
    conn.execute(
        """insert into training_dataset_diffs (diff_id, base_dataset_version_id, dataset_version_id, counts, by_reason,
               split_changes, samples, created_at) values (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, now()))""",
        (did, base_id, new_id_, jsonb(counts), jsonb(by_reason), jsonb(sc), jsonb(samples), now),
    )
    return DatasetDiff(did, counts, by_reason, sc, samples)
