"""Candidate recipes for regular_60m (DP 3.02-3.03; OQ-72): which family / parameter layers a training run fits.

Recipes:
  market_logit            the Phase 1 model (config/train.yaml)
  market_event_logit      + event features                      model_family market_event_logit, layers market
  gbdt_direction          GBDT on the same inputs (comparator)  model_family gbdt,               layers market
  market_sector           market_event_logit + sector offsets    model_family market_event_logit, layers market_sector
  market_sector_company   + company offsets (shrunk)             model_family market_event_logit, layers market_sector_company
  event_typed_logit       market_event_logit + evf-0.2 typed earnings / filing timing (OQ-86), same family
  gbdt_typed              GBDT on the event_typed_logit inputs                          model_family gbdt
  volume_logit            market_event_logit + vlf-0.1 relative volume (OQ-93), same family
  gbdt_volume             GBDT on the volume_logit inputs                               model_family gbdt
`augment()` adds whatever derived columns a fitted model reads (event features point in time, group indicators,
relative volume from the 1-minute volume cache), so
training, evaluation and live inference build the same inputs.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from sr.features.volume_feats import add_volume_features, needs_volume
from sr.train.models.hierarchical import with_groups
from sr.train.models.market_event import (
    fit_gbdt_direction,
    fit_market_event_logit,
    needs_events,
    typed_event_features,
    volume_features,
    with_events,
)

RECIPES = ("market_logit", "market_event_logit", "gbdt_direction", "market_sector", "market_sector_company",
           "event_typed_logit", "gbdt_typed", "volume_logit", "gbdt_volume")  # fmt: skip
VOLUME_RECIPES = ("volume_logit", "gbdt_volume")


def family_and_layers(recipe: str) -> tuple[str, str]:
    return {
        "market_logit": ("market_logit", "market"),
        "market_event_logit": ("market_event_logit", "market"),
        "gbdt_direction": ("gbdt", "market"),
        "market_sector": ("market_event_logit", "market_sector"),
        "market_sector_company": ("market_event_logit", "market_sector_company"),
        "event_typed_logit": ("market_event_logit", "market"),
        "gbdt_typed": ("gbdt", "market"),
        "volume_logit": ("market_event_logit", "market"),
        "gbdt_volume": ("gbdt", "market"),
    }[recipe]


def augment(frame: pd.DataFrame, features: list[str], event_times: pd.DataFrame | None) -> pd.DataFrame:
    out = frame
    if needs_events(features) and not all(
        f"f_{f}" in out.columns for f in features if f.startswith("event_")
    ):
        out = with_events(out, event_times)
    if needs_volume(features) and not all(
        f"f_{f}" in out.columns for f in features if f.startswith("vol_rel_")
    ):
        out = add_volume_features(out)  # raises past the bought history: no live volume source (OQ-93)
    groups = [f for f in features if f.startswith("grp_")]
    return with_groups(out, groups) if groups else out


def fit_candidate(kept: pd.DataFrame, recipe: str, seed: int) -> Any:
    """kept: dataset rows with split; event columns are added here when the recipe reads them."""
    if recipe not in RECIPES or recipe == "market_logit":
        raise ValueError(f"unknown candidate recipe {recipe!r}; one of {RECIPES[1:]}")
    if recipe == "market_event_logit":
        return fit_market_event_logit(kept, seed)
    if recipe == "gbdt_direction":
        return fit_gbdt_direction(kept, seed)
    if recipe == "event_typed_logit":
        return fit_market_event_logit(kept, seed, typed_event_features())
    if recipe == "gbdt_typed":
        return fit_gbdt_direction(kept, seed, typed_event_features())
    if recipe == "volume_logit":
        return fit_market_event_logit(augment(kept, volume_features(), None), seed, volume_features())
    if recipe == "gbdt_volume":
        return fit_gbdt_direction(augment(kept, volume_features(), None), seed, volume_features())
    from sr.train.models.hierarchical import fit_layers

    return fit_layers(kept, recipe, seed)
