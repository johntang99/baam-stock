"""Reliability curves and confusion matrices for 3-class forecasts (DP 3.04; MP §2.2 验证总览; OQ-72)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from sr.eval.metrics import CLASSES


def reliability(
    p: np.ndarray, y: np.ndarray, bins: int = 10, classes: Sequence[str] = CLASSES
) -> dict[str, Any]:
    """Per class (one vs rest): equal-width bins of the forecast probability -> mean forecast, observed frequency,
    count. Empty bins are left out. y: class indices."""
    edges = np.linspace(0, 1, bins + 1)
    out: dict[str, Any] = {}
    for k, c in enumerate(classes):
        pk = p[:, k] if len(p) else np.zeros(0)
        hit = (y == k).astype(float)
        idx = np.clip(np.digitize(pk, edges[1:-1]), 0, bins - 1)
        pts = []
        for b in range(bins):
            m = idx == b
            if m.any():
                pts.append(
                    {
                        "bin": b,
                        "forecast": round(float(pk[m].mean()), 4),
                        "observed": round(float(hit[m].mean()), 4),
                        "n": int(m.sum()),
                    }
                )
        out[c] = pts
    return out


def max_gap(curve: dict[str, Any], min_n: int = 10) -> float:
    """Largest |observed − forecast| over bins with at least min_n rows (0 when none)."""
    gaps = [abs(pt["observed"] - pt["forecast"]) for pts in curve.values() for pt in pts if pt["n"] >= min_n]
    return round(max(gaps), 4) if gaps else 0.0


def confusion(p: np.ndarray, y: np.ndarray, classes: Sequence[str] = CLASSES) -> dict[str, dict[str, int]]:
    """{actual: {predicted: count}} with the predicted class = arg max."""
    pred = p.argmax(axis=1) if len(p) else np.zeros(0, dtype=int)
    return {
        a: {b: int(((y == i) & (pred == j)).sum()) for j, b in enumerate(classes)}
        for i, a in enumerate(classes)
    }
