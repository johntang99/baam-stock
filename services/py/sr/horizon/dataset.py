"""Mid-horizon datasets (DP 5.05; AC-62, AC-65; config/horizon.yaml dataset; OQ-75).

One row per security x origin session D (a 16:30 forecast on D): hz-0.1 features as of D 16:30 ET, the window
D+1 close -> D+1+k close, sigma-h from windows ended by D 16:30, threshold and label. Rows whose window is not over
by the dataset's as_of are excluded (`window_not_ended`); rows without sigma (`no_sigma`) or bars (`missing_bars`)
too. Splits are chronological on the origin session — train | calibration | validation | holdout (the last
`holdout_sessions` origins, >= 2 years) — with an embargo of k + 1 sessions before each later split, because
neighbouring windows overlap. `primary` marks one window every k sessions (fixed phase from the first origin): the
non-overlapping rows the primary score uses (roadmap §1.4). Registered in training_dataset_versions like the
intraday datasets (rows.parquet next to the manifest), so load_dataset() reads both.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from sr.config import load, repo_root
from sr.db import Conn, jsonb
from sr.horizon import labels as lb
from sr.horizon.bars import load_bars, with_index
from sr.horizon.features import bar_features, publish_at, row_features
from sr.horizon.fundamentals import load_pit
from sr.ids import new_id
from sr.timeguard import ensure_utc

SPLITS = ("train", "calibration", "validation", "holdout")


def cfg() -> dict[str, Any]:
    return dict(load("horizon"))


def build_frame(
    bars: pd.DataFrame,
    weights: dict[str, dict[str, float]],
    target_id: str,
    as_of: datetime,
    facts: pd.DataFrame | None = None,
    event_times: pd.DataFrame | None = None,
    earnings_times: pd.DataFrame | None = None,
    vix: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Pure: bars (with_index applied) for the securities and their baskets -> labelled rows.
    `weights`: security_id -> basket weights (benchmark version in force). `earnings_times`: the filing calendar
    (security + peers) for the hz-0.2 earnings columns (OQ-87). `vix`: sec_vix daily bars for the hz-0.3 columns (OQ-89)."""
    k = lb.sessions_of(target_id)
    t = ensure_utc(as_of, "as_of")
    facts = facts if facts is not None else pd.DataFrame(columns=["security_id", "metric", "available_at"])
    idx = bars.pivot(index="session_date", columns="security_id", values="tr_index").sort_index()
    dr = bars.pivot(index="session_date", columns="security_id", values="day_ret").sort_index()
    rows = []
    for sec, w in weights.items():
        if sec not in idx.columns:
            continue
        feats = bar_features(idx, dr, sec, w, earnings_times, vix)
        real = lb.realised(idx, sec, w, k).set_index("origin")
        hist = real.reset_index()
        for d in idx.index:
            pub = publish_at(d)
            if pub > t.to_pydatetime():
                break
            r = real.loc[d] if d in real.index else None
            ended = hist[pd.to_datetime(hist["end_at"], utc=True) <= pub]
            sig = lb.sigma_h(ended[["end_at", "relative_pp"]], pub, k)
            row: dict[str, Any] = {"security_id": sec, "session_date": d, "sample_ts": pub, "target_id": target_id,
                                   "sigma_hat_pp": sig.sigma_hat_pp, "label": None, "threshold_pp": None,
                                   "relative_pp": None, "window_start": None, "window_end": None, "window_end_at": None,
                                   "exclusion": None}  # fmt: skip
            row |= {c: feats.at[d, c] for c in feats.columns}
            row |= row_features(sec, pub, facts, event_times)
            if r is None or pd.isna(r["relative_pp"]):
                row["exclusion"] = "missing_bars" if r is not None else "window_not_ended"
            elif pd.Timestamp(r["end_at"]) > t:
                row["exclusion"] = "window_not_ended"
            elif sig.sigma_hat_pp is None:
                row["exclusion"] = "no_sigma"
            else:
                cls, thr = lb.label(float(r["relative_pp"]), sig.sigma_hat_pp)
                row |= {"label": cls, "threshold_pp": thr}
            if r is not None:
                row |= {"relative_pp": None if pd.isna(r["relative_pp"]) else float(r["relative_pp"]),
                        "window_start": r["start"], "window_end": r["end"], "window_end_at": r["end_at"]}  # fmt: skip
            rows.append(row)
    f = pd.DataFrame(rows)
    return assign_splits(f, k) if len(f) else f


def assign_splits(f: pd.DataFrame, k: int) -> pd.DataFrame:
    c = cfg()["dataset"]
    f = f.copy()
    kept_days = sorted(f.loc[f["exclusion"].isna(), "session_date"].unique())
    f["split"] = None
    f["primary"] = False
    if not kept_days:
        return f
    n_hold, n_val, n_cal = (
        int(c["holdout_sessions"]),
        int(c["validation_sessions"]),
        int(c["calibration_sessions"]),
    )
    n = len(kept_days)
    bounds = {"holdout": max(0, n - n_hold)}
    bounds["validation"] = max(0, bounds["holdout"] - n_val)
    bounds["calibration"] = max(0, bounds["validation"] - n_cal)
    pos = {d: i for i, d in enumerate(kept_days)}
    emb = k + 1

    def split_of(i: int) -> str | None:
        for name, nxt in (("train", "calibration"), ("calibration", "validation"), ("validation", "holdout")):
            if i < bounds[nxt]:
                return None if i >= bounds[nxt] - emb and name != "holdout" else name
        return "holdout"

    for j, d in enumerate(f["session_date"]):
        ex: Any = f.at[j, "exclusion"]
        if ex is not None and not pd.isna(ex):
            continue
        s = split_of(pos[d])
        if s is None:
            f.at[j, "exclusion"] = "embargo"
        else:
            f.at[j, "split"] = s
            f.at[j, "primary"] = pos[d] % k == 0
    return f


@dataclass(frozen=True)
class HorizonDataset:
    dataset_version_id: str
    row: dict[str, Any]
    frame: pd.DataFrame


def build_dataset(
    conn: Conn,
    security_ids: list[str],
    target_id: str,
    start: date,
    end: date,
    as_of: datetime,
    out_dir: Path | None = None,
    event_times: pd.DataFrame | None = None,
    earnings_times: pd.DataFrame | None = None,
    with_vix: bool = False,
) -> HorizonDataset:
    """Bars, fundamentals and events as available by as_of -> frame -> one training_dataset_versions row."""
    from sr.features.event_feats import event_times as db_event_times
    from sr.snapshot.builder import benchmark_version

    weights: dict[str, dict[str, float]] = {}
    bvs: dict[str, str] = {}
    for s in security_ids:
        bvs[s], weights[s] = benchmark_version(conn, s, end)
    universe = sorted(set(security_ids) | {c for w in weights.values() for c in w})
    bars = with_index(load_bars(conn, universe, start, end, as_of))
    facts = load_pit(conn, security_ids, as_of)
    ev = event_times if event_times is not None else db_event_times(conn, security_ids, as_of)
    if earnings_times is not None:
        earnings_times = earnings_times[
            pd.to_datetime(earnings_times["known_at"], utc=True) <= pd.Timestamp(as_of)
        ]
    vix = load_bars(conn, ["sec_vix"], start - timedelta(days=60), end, as_of) if with_vix else None
    if with_vix and (vix is None or vix.empty):
        raise ValueError("no sec_vix daily bars available by as_of (sr horizon vix --backfill)")
    f = build_frame(bars, weights, target_id, as_of, facts, ev, earnings_times, vix)
    src = {"benchmark_versions": bvs, "bars": "daily_bars", "fundamentals": "fundamental_snapshots",
           "horizon": cfg()["version"]} | ({"earnings": "sec_filing_calendar"} if earnings_times is not None else {}) | (
               {"vix": "daily_bars:sec_vix"} if with_vix else {})  # fmt: skip
    return register(conn, f, target_id, as_of, src, out_dir)


def register(
    conn: Conn,
    f: pd.DataFrame,
    target_id: str,
    as_of: datetime,
    sources: dict[str, Any],
    out_dir: Path | None = None,
) -> HorizonDataset:
    c = cfg()
    ds_id = new_id("ds")
    d = (out_dir or repo_root() / load("dataset")["output_dir"]) / ds_id
    d.mkdir(parents=True, exist_ok=True)
    frame = f.copy()
    frame["sample_ts"] = pd.to_datetime(frame["sample_ts"], utc=True)
    frame.to_parquet(d / "rows.parquet", index=False)
    kept = frame[frame["exclusion"].isna()]
    splits = []
    for s in SPLITS:
        days = kept.loc[kept["split"] == s, "session_date"]
        if len(days):
            splits.append({"name": s, "start": str(days.min()), "end": str(days.max()),
                           "embargo_days": lb.sessions_of(target_id) + 1})  # fmt: skip
    manifest = {"dataset_version_id": ds_id, "target_id": target_id, "as_of": ensure_utc(as_of, "as_of").isoformat(),
                "rows_sha256": hashlib.sha256((d / "rows.parquet").read_bytes()).hexdigest()}  # fmt: skip
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    try:
        manifest_path = str((d / "manifest.json").relative_to(repo_root()))
    except ValueError:
        manifest_path = str(d / "manifest.json")
    row = {
        "dataset_version_id": ds_id,
        "target_id": target_id,
        "feature_set_version": c["features"]["feature_set_version"],
        "label_version": c["dataset"]["label_version"],
        "source_versions": sources,
        "time_range": {
            "start": str(frame["session_date"].min()) if len(frame) else None,
            "end": str(frame["session_date"].max()) if len(frame) else None,
        },  # fmt: skip
        "splits": splits,
        "availability_check_passed": bool(
            (pd.to_datetime(kept["window_end_at"], utc=True) <= ensure_utc(as_of, "as_of")).all()
        ),
        "n_rows": int(len(kept)),
        "n_trading_days": int(kept["session_date"].nunique()),
        "n_event_clusters": 0,
        "class_balance": {k: int(v) for k, v in kept["label"].value_counts().items()},
        "exclusions": {k: int(v) for k, v in frame["exclusion"].value_counts().items()},
        "parent_dataset_version_id": None,
        "manifest_path": manifest_path,
    }
    jcols = {"source_versions", "time_range", "splits", "class_balance", "exclusions"}
    cols = list(row)
    conn.execute(
        f"insert into training_dataset_versions ({', '.join(cols)}) values ({', '.join('%s::target_id' if x == 'target_id' else '%s' for x in cols)})",
        [jsonb(row[x]) if x in jcols else row[x] for x in cols],
    )
    return HorizonDataset(ds_id, row, frame)
