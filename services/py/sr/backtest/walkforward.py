"""Walk-forward out-of-sample forecasts (roadmap-0.3 §2.2 ②: 按时间滚动前推验证; DP 6.05; AC-71; OQ-76).

Folds start after `min_train_sessions` labelled sessions and every `retrain_every_sessions` after that. Each fold's
model (the horizon model: L2 multinomial logit on hz-0.1 + calibration) is trained only on rows whose window had
ENDED by the fold's first forecast (16:30 ET of its first session): labels known later are refused (LookaheadError
via assert_not_after). The last `calibration_sessions` of that training data calibrate. The fold then forecasts its
own sessions — out of sample by construction.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from sr.config import load
from sr.eval.metrics import CLASSES
from sr.horizon.features import names, publish_at
from sr.timeguard import assert_not_after
from sr.train.calibrate import Calibrator
from sr.train.train import design, fit_logit


def cfg() -> dict[str, Any]:
    return dict(load("signals")["backtest"]["walk_forward"])


def folds(days: list[Any], c: dict[str, Any] | None = None) -> list[tuple[Any, Any]]:
    """[(first session, first session of the next fold or None)]."""
    c = c or cfg()
    starts = days[int(c["min_train_sessions"]) :: int(c["retrain_every_sessions"])]
    return [(s, starts[i + 1] if i + 1 < len(starts) else None) for i, s in enumerate(starts)]


def oos_forecasts(frame: pd.DataFrame, seed: int = 20261130, c: dict[str, Any] | None = None) -> pd.DataFrame:
    """frame: a horizon dataset frame (sr.horizon.dataset.build_frame). Returns one row per security x session of the
    out-of-sample period: probabilities, the locked sigma, the fold and its model reference."""
    c = c or cfg()
    mc = load("horizon")["model"]
    feats = names()
    labelled = frame[frame["label"].notna()].copy()
    labelled["window_end_at"] = pd.to_datetime(labelled["window_end_at"], utc=True)
    days = sorted(frame["session_date"].unique())
    out = []
    for i, (start, nxt) in enumerate(folds(days, c)):
        cutoff = publish_at(start)
        known = labelled[labelled["window_end_at"] <= cutoff]
        assert_not_after(known["window_end_at"], cutoff, "walk-forward training labels")
        kd = sorted(known["session_date"].unique())
        cal_days = set(kd[-int(c["calibration_sessions"]) :])
        tr, cal = known[~known["session_date"].isin(cal_days)], known[known["session_date"].isin(cal_days)]
        if tr["label"].nunique() < 2:
            continue
        model = fit_logit(tr, feats, float(mc["C"]), int(mc["max_iter"]), seed + i)
        y = cal["label"].map({k: j for j, k in enumerate(CLASSES)}).to_numpy(dtype=int)
        model.calibrator = Calibrator.fit(
            model.raw_proba(design(cal, feats)),
            y,
            int(load("train")["calibration"]["isotonic_min_rows"]),
            float(load("train")["calibration"].get("prob_floor", 0.0)),
        )
        part = frame[
            (frame["session_date"] >= start) & ((frame["session_date"] < nxt) if nxt is not None else True)
        ]
        part = part[part["sigma_hat_pp"].notna()]
        if part.empty:
            continue
        p = np.asarray(model.proba(design(part, feats)))
        for (_, r), pr in zip(part.iterrows(), p, strict=True):
            out.append({
                "security_id": r["security_id"], "session_date": r["session_date"], "fold": i, "model_ref": f"wf{i}:{start}",
                "probabilities": {k: float(v) for k, v in zip(CLASSES, pr, strict=True)}, "sigma_hat_pp": float(r["sigma_hat_pp"]),
                "event_count_5d": float(r.get("f_event_count_5d") or 0.0), "train_rows": len(tr), "train_last_label_end": known["window_end_at"].max(),
            })  # fmt: skip
    return pd.DataFrame(out)
