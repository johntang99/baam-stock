"""Three parameter layers for regular_60m (DP 3.03; S3 §8.2; D-36; OQ-72).

market (pooled) -> + sector offset -> + company offset. Offsets are indicator columns (grp_sector_<s>,
grp_company_<security>) in the same L2 logistic fit, multiplied by a fixed factor instead of being standardised, so
the ridge penalty pulls them towards 0 (shrinkage: smaller factor = stronger pull). A security the model never saw
has all its indicators at 0, so it is forecast with the market (and sector) layers only: market_sector_only for a
newly onboarded company (D-36) needs no separate code path.
"""

from __future__ import annotations

from functools import cache

import pandas as pd

from sr.config import load
from sr.train.models.market_event import event_features
from sr.train.train import MarketLogit, fit_logit

LAYERS = ("market", "market_sector", "market_sector_company")


def _slug(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s.lower()).strip("_")


@cache
def _sectors() -> dict[str, str]:
    field = load("train_candidates")["hierarchical"]["sector_field"]
    return {
        "sec_" + str(c["ticker"]).lower(): _slug(str(c.get(field) or "unknown"))
        for c in load("universe")["securities"]
    }


def sector_of(security_id: str) -> str:
    return _sectors().get(security_id, "unknown")


def group_columns(frame: pd.DataFrame, layers: str) -> list[str]:
    if layers not in LAYERS:
        raise ValueError(f"param_layers must be one of {LAYERS}")
    secs = sorted(frame["security_id"].unique())
    cols: list[str] = []
    if layers in ("market_sector", "market_sector_company"):
        cols += [f"grp_sector_{s}" for s in sorted({sector_of(x) for x in secs})]
    if layers == "market_sector_company":
        cols += [f"grp_company_{x}" for x in secs]
    return cols


def with_groups(frame: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Adds f_grp_* indicator columns for the given model columns (unknown security -> all 0)."""
    out = frame.copy()
    sec = out["security_id"].astype(str)
    for c in cols:
        if c.startswith("grp_sector_"):
            out[f"f_{c}"] = (sec.map(sector_of) == c.removeprefix("grp_sector_")).astype(float)
        elif c.startswith("grp_company_"):
            out[f"f_{c}"] = (sec == c.removeprefix("grp_company_")).astype(float)
    return out


def fit_layers(kept: pd.DataFrame, layers: str, seed: int) -> MarketLogit:
    """kept must already carry the event columns (market_event.with_events)."""
    h = load("train_candidates")["hierarchical"]
    c = load("train_candidates")["market_event_logit"]
    tr = kept[kept["split"] == "train"]
    groups = group_columns(tr, layers)
    tr = with_groups(tr, groups)
    scale = {
        g: float(h["sector_scale"] if g.startswith("grp_sector_") else h["company_scale"]) for g in groups
    }
    m = fit_logit(
        tr, [*event_features(), *groups], float(c["C"]), int(c["max_iter"]), seed, "market_event_logit", scale
    )
    m.hyperparams["param_layers"] = layers
    return m
