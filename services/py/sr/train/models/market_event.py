"""market_event_logit candidate and its GBDT comparator for regular_60m (DP 3.02; D-24; OQ-72).

market_event_logit = the market_logit inputs (config/train.yaml) + event features (sr/features/event_feats.py),
same L2 multinomial logistic regression and calibration. gbdt (direction) = HistGradientBoostingClassifier on the
same inputs, NaN handled natively, calibrated the same way; it is a comparator, not the preferred model (D-24).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from sr.config import load
from sr.eval.metrics import CLASSES
from sr.features.event_feats import add_event_features, add_typed_event_features, typed_names
from sr.features.event_feats import names as event_names
from sr.train.calibrate import Calibrator
from sr.train.train import MarketLogit, design, fit_logit


def market_features() -> list[str]:
    return list(load("train")["market_logit"]["features"])


def event_features() -> list[str]:
    return [*market_features(), *event_names()]


def typed_event_features() -> list[str]:
    """market + evf-0.1 + evf-0.2 typed timing (OQ-86)."""
    return [*event_features(), *typed_names()]


def volume_features() -> list[str]:
    """market + evf-0.1 + vlf-0.1 relative volume (OQ-93)."""
    from sr.features.volume_feats import names as volume_names

    return [*event_features(), *volume_names()]


def needs_events(features: list[str]) -> bool:
    return any(f.startswith("event_") for f in features)


def with_events(frame: pd.DataFrame, times: pd.DataFrame | None) -> pd.DataFrame:
    """Adds the event columns, evf-0.1 and evf-0.2 (point in time per row); no event table -> no known event."""
    t = (
        times
        if times is not None
        else pd.DataFrame(columns=["security_id", "event_id", "known_at", "category"])
    )
    return add_typed_event_features(add_event_features(frame, t), t)


def fit_market_event_logit(kept: pd.DataFrame, seed: int, features: list[str] | None = None) -> MarketLogit:
    c = load("train_candidates")["market_event_logit"]
    tr = kept[kept["split"] == "train"]
    return fit_logit(
        tr, features or event_features(), float(c["C"]), int(c["max_iter"]), seed, family="market_event_logit"
    )


@dataclass
class GbdtDirection:
    features: list[str]
    classes: list[str]
    model: HistGradientBoostingClassifier
    calibrator: Calibrator | None = None
    hyperparams: dict[str, Any] = field(default_factory=dict)
    family: str = "gbdt"

    def raw_proba(self, X: np.ndarray) -> np.ndarray:
        p = np.asarray(self.model.predict_proba(X))
        out = np.full((len(X), len(self.classes)), 1e-6)
        for j, c in enumerate(self.model.classes_):
            out[:, int(c)] = p[:, j]
        return np.asarray(out / out.sum(axis=1, keepdims=True))

    def proba(self, X: np.ndarray) -> np.ndarray:
        p = self.raw_proba(X)
        return self.calibrator.transform(p) if self.calibrator else p


def fit_gbdt_direction(kept: pd.DataFrame, seed: int, features: list[str] | None = None) -> GbdtDirection:
    g = load("train_candidates")["gbdt_direction"]
    feats = features or event_features()
    tr = kept[kept["split"] == "train"]
    if tr["label"].nunique() < 2:
        raise ValueError("the train split needs at least two label classes")
    y = tr["label"].map({c: i for i, c in enumerate(CLASSES)}).to_numpy()
    # a column with no value on any train row (e.g. VIX on Databento data, OQ-80) cannot be binned: leave it out
    X = design(tr, feats)
    empty = [f for j, f in enumerate(feats) if np.isnan(X[:, j]).all()]
    feats = [f for f in feats if f not in empty]
    hp = {k: g[k] for k in ("max_iter", "learning_rate", "max_leaf_nodes", "min_samples_leaf")}
    clf = HistGradientBoostingClassifier(
        max_iter=int(hp["max_iter"]),
        learning_rate=float(hp["learning_rate"]),
        max_leaf_nodes=int(hp["max_leaf_nodes"]),
        min_samples_leaf=int(hp["min_samples_leaf"]),
        random_state=seed,
    )
    clf.fit(design(tr, feats), y)
    return GbdtDirection(
        feats,
        list(CLASSES),
        clf,
        hyperparams=hp | {"seed": seed} | ({"dropped_empty_features": empty} if empty else {}),
    )
