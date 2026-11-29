"""Day-block bootstrap (D-30, MP §7.1): resample whole trading days with replacement, fixed seed.

Overlapping 60-minute windows on the same day are not independent, so a day is the resampling unit.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from sr.config import load


@dataclass(frozen=True)
class BootstrapResult:
    estimate: float
    ci_low: float
    ci_high: float
    n_resamples: int
    n_blocks: int
    seed: int
    samples: np.ndarray


def _blocks(day_keys: Sequence[Hashable]) -> list[np.ndarray]:
    order: dict[Hashable, list[int]] = {}
    for i, k in enumerate(day_keys):
        order.setdefault(k, []).append(i)
    return [np.asarray(v) for v in order.values()]


def resample_indices(day_keys: Sequence[Hashable], rng: np.random.Generator) -> np.ndarray:
    """One bootstrap draw: pick len(days) days with replacement and return all indices of each picked day."""
    blocks = _blocks(day_keys)
    pick = rng.integers(0, len(blocks), size=len(blocks))
    return np.concatenate([blocks[j] for j in pick])


def block_bootstrap(
    values: Sequence[float] | np.ndarray,
    day_keys: Sequence[Hashable],
    seed: int,
    stat: Callable[[np.ndarray], float] = lambda x: float(np.mean(x)),
    n_resamples: int | None = None,
    ci: float | None = None,
) -> BootstrapResult:
    cfg = load("eval")["bootstrap"]
    n = int(cfg["n_resamples"]) if n_resamples is None else n_resamples
    level = float(cfg["ci"]) if ci is None else ci
    v = np.asarray(values, dtype=float)
    if len(v) != len(day_keys) or len(v) == 0:
        raise ValueError("values and day_keys must be non-empty and the same length")
    rng = np.random.default_rng(seed)
    samples = np.empty(n)
    for i in range(n):
        samples[i] = stat(v[resample_indices(day_keys, rng)])
    a = (1 - level) / 2
    return BootstrapResult(
        stat(v),
        float(np.quantile(samples, a)),
        float(np.quantile(samples, 1 - a)),
        n,
        len(_blocks(day_keys)),
        seed,
        samples,
    )


def paired_block_bootstrap(
    candidate: Sequence[float],
    comparator: Sequence[float],
    day_keys: Sequence[Hashable],
    seed: int,
    n_resamples: int | None = None,
) -> BootstrapResult:
    """CI of mean(candidate − comparator) on the common sample (e.g. per-prediction Brier)."""
    d = np.asarray(candidate, dtype=float) - np.asarray(comparator, dtype=float)
    return block_bootstrap(d, day_keys, seed, n_resamples=n_resamples)


# ---------------------------------------------------------------- event-cluster blocks (DP 3.04; D-19; OQ-72)
def merge_macro_clusters(first_known: dict[str, Any], window_min: float) -> dict[str, str]:
    """{cluster_id: merged id}: clusters whose first known times are within `window_min` minutes of each other
    (chained, e.g. one macro shock hitting two companies minutes apart) become one cluster (D-19 macro_shock)."""
    items = sorted(first_known.items(), key=lambda kv: kv[1])
    out: dict[str, str] = {}
    head, last = None, None
    for cid, t in items:
        if head is None or last is None or (t - last).total_seconds() / 60 > window_min:
            head = cid
        out[cid] = head
        last = t
    return out


def block_keys(
    session_dates: Sequence[Hashable],
    clusters: Sequence[Hashable | None],
    merged: dict[str, str] | None = None,
) -> list[str]:
    """Resampling unit per row: its (merged) event cluster when it has one, else its trading day. Rows of one
    cluster stay together across days and securities; other rows are grouped by day (D-30 + D-19)."""
    m = merged or {}
    return [
        f"evc:{m.get(str(c), str(c))}" if c is not None and str(c) not in ("", "nan", "None") else f"day:{d}"
        for d, c in zip(session_dates, clusters, strict=True)
    ]


def n_clusters(clusters: Sequence[Hashable | None], merged: dict[str, str] | None = None) -> int:
    m = merged or {}
    return len(
        {m.get(str(c), str(c)) for c in clusters if c is not None and str(c) not in ("", "nan", "None")}
    )


def index_bootstrap(
    n_rows: int,
    keys: Sequence[Hashable],
    stat: Callable[[np.ndarray], float],
    seed: int,
    n_resamples: int,
    level: float,
) -> tuple[float, float, float]:
    """Block bootstrap of any statistic of row indices: (estimate, ci_low, ci_high)."""
    if n_rows == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    samples = np.array([stat(resample_indices(keys, rng)) for _ in range(n_resamples)])
    a = (1 - level) / 2
    return stat(np.arange(n_rows)), float(np.nanquantile(samples, a)), float(np.nanquantile(samples, 1 - a))
