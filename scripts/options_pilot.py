"""Options pilot (OQ-108): NVDA option quotes one minute before each close -> implied move. Research only.

Spends Databento credits ONLY with --fetch --yes and a priced total <= --max-usd (user-approved pilot: <= $5).
  estimate  free: metadata.get_cost per request (one minute before each session's close of cbbo-1m, and that
            session's definitions), summed
  fetch     re-estimates, refuses above --max-usd, downloads into data/databento/opra/<SYM>/ (git-ignored),
            appends to its manifest.jsonl
  compare   no network: on the pooled horizon dataset (local research database), does log(implied move) improve the
            mv-0.1 move-size range of the stock (relative to its peer basket)? mv-0.1 is fitted on the train split of
            all stocks; within the pilot window the stock's rows are split in time halves: fit on the first, pinball
            loss (p10/p50/p90) on the second, "mv-0.1 recalibrated" vs "mv-0.1 + implied move"; 5d / 20d use
            non-overlapping windows
  analyse   no network: at-the-money implied volatility (nearest expiry >= 7 calendar days, 2 strikes around the
            spot, calls and puts, mid quotes, Black-Scholes with a flat rate) -> implied move over 1 / 5 / 20
            sessions, compared with the realised moves (daily bars in the local research database)

    uv run python scripts/options_pilot.py estimate --symbol NVDA --from 2025-12-05 --to 2026-12-04
    uv run python scripts/options_pilot.py fetch --symbol NVDA --from … --to … --max-usd 5 --yes
    DIRECT_URL=postgresql://postgres@127.0.0.1:55432/realdata uv run python scripts/options_pilot.py analyse --symbol NVDA
    DIRECT_URL=… uv run python scripts/options_pilot.py compare --symbol NVDA --datasets ds_1d,ds_5d,ds_20d
"""

from __future__ import annotations

import argparse
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.calendar import get_calendar
from sr.config import repo_root

DS = "OPRA.PILLAR"
RATE = 0.04  # flat annual rate for the pilot
WORKERS = 8  # parallel Databento requests (pricing and download)
OUT = repo_root() / "data" / "databento" / "opra"


def sessions(a: date, b: date) -> list[Any]:
    return [s for s in get_calendar().open_sessions(a, b) if s.close_at is not None]


def requests(sym: str, a: date, b: date) -> list[dict[str, Any]]:
    out = []
    for s in sessions(a, b):
        close = s.close_at
        day0 = datetime.combine(s.session_date, datetime.min.time(), UTC)
        out.append({"name": f"cbbo1m_{s.session_date}", "schema": "cbbo-1m", "start": (close - timedelta(minutes=2)).isoformat(),
                    "end": (close - timedelta(minutes=1)).isoformat()})  # fmt: skip
        out.append({"name": f"definition_{s.session_date}", "schema": "definition", "start": day0.isoformat(),
                    "end": (day0 + timedelta(days=1)).isoformat()})  # fmt: skip
    for r in out:
        r |= {"dataset": DS, "symbols": [f"{sym}.OPT"], "stype_in": "parent"}
    return out


def _client() -> Any:
    import databento as db

    from sr.marketdata.providers.databento import api_key

    return db.Historical(api_key())


def _kw(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in ("dataset", "schema", "symbols", "stype_in", "start", "end")}


def estimate(c: Any, reqs: list[dict[str, Any]]) -> dict[str, Any]:
    def price(r: dict[str, Any]) -> None:
        r["usd"] = float(c.metadata.get_cost(**_kw(r)))

    # one request per trading day; serial pricing of 10 years took > 1.5 h
    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(price, reqs))
    usd = {"cbbo-1m": 0.0, "definition": 0.0}
    for r in reqs:
        usd[r["schema"]] += r["usd"]
    return {"requests": len(reqs), "usd_by_schema": {k: round(v, 4) for k, v in usd.items()},
            "usd_total": round(sum(usd.values()), 4)}  # fmt: skip


def fetch(c: Any, sym: str, reqs: list[dict[str, Any]], max_usd: float, yes: bool) -> dict[str, Any]:
    est = estimate(c, reqs)
    if est["usd_total"] > max_usd:
        raise SystemExit(f"refused: estimate ${est['usd_total']} > --max-usd {max_usd}")
    if not yes:
        raise SystemExit(f"estimate ${est['usd_total']}: add --yes once a person approved it")
    from databento.common.error import BentoServerError

    d = OUT / sym
    d.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()

    def get(r: dict[str, Any]) -> int:
        f = d / f"{r['name']}.parquet"
        if f.exists():
            return 0
        for attempt in range(5):  # Databento answers 504 now and then under load; retry with backoff
            try:
                df = c.timeseries.get_range(**_kw(r)).to_df()
                break
            except BentoServerError as e:  # 5xx only; client errors (4xx) still stop the run
                if attempt == 4 or e.http_status < 500:
                    raise
                time.sleep(10 * 2**attempt)
        df.to_parquet(f.with_suffix(".partial"))
        f.with_suffix(".partial").rename(f)  # a half-written file never counts as fetched
        with lock, open(d / "manifest.jsonl", "a") as m:
            m.write(json.dumps({"file": f.name, "rows": len(df), "usd_est": r["usd"],
                                "fetched_at": datetime.now(UTC).isoformat()}) + "\n")  # fmt: skip
        return 1

    with ThreadPoolExecutor(WORKERS) as ex:
        got = sum(ex.map(get, reqs))
    return est | {"files_fetched": got}


# ----------------------------------------------------------------------------------------------- analyse
def _ncdf(x: np.ndarray) -> np.ndarray:
    return np.asarray(0.5 * (1 + np.vectorize(math.erf)(x / math.sqrt(2))), dtype=float)


def bs_price(cp: np.ndarray, s: float, k: np.ndarray, t: np.ndarray, vol: np.ndarray) -> np.ndarray:
    sq = vol * np.sqrt(t)
    d1 = (np.log(s / k) + (RATE + 0.5 * vol**2) * t) / sq
    d2 = d1 - sq
    disc = np.exp(-RATE * t)
    call = s * _ncdf(d1) - k * disc * _ncdf(d2)
    return np.asarray(np.where(cp == "C", call, call - s + k * disc), dtype=float)


def implied_vol(cp: np.ndarray, s: float, k: np.ndarray, t: np.ndarray, px: np.ndarray) -> np.ndarray:
    lo, hi = np.full(len(k), 1e-3), np.full(len(k), 5.0)
    for _ in range(60):  # bisection; the price rises with volatility
        mid = (lo + hi) / 2
        up = bs_price(cp, s, k, t, mid) > px
        hi, lo = np.where(up, mid, hi), np.where(up, lo, mid)
    v = (lo + hi) / 2
    return np.where((v > 2e-3) & (v < 4.9), v, np.nan)


def atm_iv(
    day: date, quotes: pd.DataFrame, defs: pd.DataFrame, spot: float, close_at: datetime
) -> dict[str, Any]:
    d = defs.drop_duplicates("instrument_id", keep="last").set_index("instrument_id")
    q = quotes.groupby("instrument_id").last()
    q = q.join(d[["expiration", "strike_price", "instrument_class"]], how="inner")
    q = q[(q["bid_px_00"] > 0) & (q["ask_px_00"] >= q["bid_px_00"])]
    exp = pd.to_datetime(q["expiration"], utc=True)
    q = q.assign(t=(exp - pd.Timestamp(close_at)).dt.total_seconds() / (365.0 * 86400), exp_day=exp.dt.date)
    q = q[q["t"] >= 7 / 365]
    if q.empty:
        return {"session_date": day, "iv": np.nan, "n_quotes": 0}
    near = q[q["exp_day"] == q["exp_day"].min()]
    strikes = np.sort(near["strike_price"].unique())
    two = strikes[np.argsort(np.abs(strikes - spot))[:2]]
    a = near[near["strike_price"].isin(two)]
    mid = ((a["bid_px_00"] + a["ask_px_00"]) / 2).to_numpy(float)
    iv = implied_vol(
        a["instrument_class"].astype(str).to_numpy(),
        spot,
        a["strike_price"].to_numpy(float),
        a["t"].to_numpy(float),
        mid,
    )
    spread = ((a["ask_px_00"] - a["bid_px_00"]) / ((a["ask_px_00"] + a["bid_px_00"]) / 2)).to_numpy(float)
    return {"session_date": day, "iv": float(np.nanmean(iv)) if np.isfinite(iv).any() else np.nan,
            "n_atm": int(np.isfinite(iv).sum()), "n_quotes": len(q), "days_to_expiry": round(float(a["t"].iloc[0]) * 365, 1),
            "rel_spread_atm": round(float(np.median(spread)), 4)}  # fmt: skip


def analyse(sym: str, a: date, b: date) -> dict[str, Any]:
    from sr.db import connect

    d = OUT / sym
    with connect() as conn:
        bars = pd.DataFrame(conn.execute(
            """select distinct on (session_date) session_date, close::float8 c, split_ratio::float8 sr, dividend_cash::float8 dc
                 from daily_bars where security_id = %s and session_date between %s and %s
                order by session_date, bar_version desc""", (f"sec_{sym.lower()}", a - timedelta(days=60), b + timedelta(days=45))).fetchall())  # fmt: skip
    bars = bars.set_index("session_date").sort_index()
    rows = []
    for s in sessions(a, b):
        fq, fd = d / f"cbbo1m_{s.session_date}.parquet", d / f"definition_{s.session_date}.parquet"
        if not (fq.exists() and fd.exists()) or s.session_date not in bars.index:
            continue
        rows.append(atm_iv(s.session_date, pd.read_parquet(fq).reset_index(), pd.read_parquet(fd).reset_index(),
                           float(bars.loc[s.session_date, "c"]), s.close_at))  # fmt: skip
    iv = pd.DataFrame(rows).set_index("session_date")
    # total-return log moves from each close (split- and dividend-adjusted)
    adj = bars["c"] * bars["sr"].fillna(1.0)[::-1].cumprod()[::-1].shift(-1, fill_value=1.0)
    lr = pd.Series(np.log(adj.astype(float)), index=adj.index).diff()
    hv20 = lr.rolling(20).std() * math.sqrt(252)
    out: dict[str, Any] = {"symbol": sym, "sessions": len(iv), "iv_missing": int(iv["iv"].isna().sum()),
                           "median_atm_quotes": float(iv["n_atm"].median()) if "n_atm" in iv else 0,
                           "median_rel_spread_atm": float(iv["rel_spread_atm"].median()) if "rel_spread_atm" in iv else None,
                           "median_iv": round(float(iv["iv"].median()), 3), "median_hv20": round(float(hv20.reindex(iv.index).median()), 3),
                           "horizons": {}}  # fmt: skip
    idx = list(bars.index)
    for h in (1, 5, 20):
        fwd = pd.Series({dd: math.log(adj.iloc[idx.index(dd) + h] / adj.iloc[idx.index(dd)])
                         for dd in iv.index if idx.index(dd) + h < len(idx)})  # fmt: skip
        j = pd.DataFrame({"implied": iv["iv"] * math.sqrt(h / 252), "hist": hv20.reindex(iv.index) * math.sqrt(h / 252),
                          "abs_move": fwd.abs()}).dropna()  # fmt: skip
        out["horizons"][f"{h}d"] = {
            "n": len(j),
            "mean_abs_move_over_implied": round(
                float((j["abs_move"] / j["implied"]).mean()), 3
            ),  # ~0.80 if right
            "inside_1sd_implied": round(float((j["abs_move"] <= j["implied"]).mean()), 3),  # ~0.68 if right
            "corr_abs_move_implied": round(float(j["abs_move"].corr(j["implied"])), 3),
            "corr_abs_move_hist20": round(float(j["abs_move"].corr(j["hist"])), 3),
        }
    iv.to_csv(d / "atm_iv.csv")
    return out


def compare(sym: str, datasets: list[str]) -> list[dict[str, Any]]:
    import importlib.util

    from sr.db import connect
    from sr.evidence.filings import calendar_path, event_times_from_calendar
    from sr.horizon.labels import sessions_of
    from sr.train.train import load_dataset

    spec = importlib.util.spec_from_file_location(
        "ms", Path(__file__).with_name("horizon_movesize_experiment.py")
    )
    assert spec and spec.loader
    ms = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ms)
    ivf = pd.read_csv(OUT / sym / "atm_iv.csv", parse_dates=["session_date"])
    ivf["session_date"] = ivf["session_date"].dt.date
    times = event_times_from_calendar(pd.read_parquet(calendar_path()))
    out = []
    with connect() as conn:
        for ds in datasets:
            row, frame = load_dataset(conn, ds)
            k = sessions_of(str(row["target_id"]))
            kept = frame[frame["exclusion"].isna() & frame["split"].notna()].reset_index(drop=True)
            kept = ms.add_inputs(conn, kept, times, k)
            kept = kept[kept["f_vix_level"].notna() & (kept["sigma_hat_pp"].astype(float) > 0)].reset_index(
                drop=True
            )
            tr = kept[kept["split"] == "train"]
            y = tr["relative_pp"].astype(float).to_numpy()
            c = float(np.median(y**2)) * 0.01
            beta = np.linalg.lstsq(ms.vol_design(tr, True), np.log(y**2 + c), rcond=None)[0]
            me = kept[kept["security_id"] == f"sec_{sym.lower()}"].merge(
                ivf[["session_date", "iv"]], on="session_date"
            )
            me = me[me["iv"].notna()].sort_values("session_date").reset_index(drop=True)
            if k > 1:
                me = me.iloc[::k].reset_index(drop=True)
            me["log_mv"] = ms.vol_design(me, True) @ beta / 2  # log scale of mv-0.1
            me["log_iv"] = np.log(me["iv"] * math.sqrt(k / 252) * 100)  # implied 1-sd move, pp
            half = len(me) // 2
            a, b = me.iloc[:half], me.iloc[half:]
            ya, yb = a["relative_pp"].astype(float).to_numpy(), b["relative_pp"].astype(float).to_numpy()
            res: dict[str, Any] = {"dataset": ds, "target": row["target_id"], "rows_fit": len(a), "rows_test": len(b),
                                   "test_from": str(b["session_date"].iloc[0]) if len(b) else None,
                                   "corr_abs_rel_move": {"mv01": round(float(np.corrcoef(np.abs(me["relative_pp"].astype(float)), np.exp(me["log_mv"]))[0, 1]), 3),
                                                         "implied": round(float(np.corrcoef(np.abs(me["relative_pp"].astype(float)), np.exp(me["log_iv"]))[0, 1]), 3)}}  # fmt: skip
            losses = {}
            for name, cols in (
                ("mv01_recal", ["log_mv"]),
                ("mv01_plus_implied", ["log_mv", "log_iv"]),
                ("implied_only", ["log_iv"]),
            ):

                def X(f: pd.DataFrame, cols: list[str] = cols) -> np.ndarray:
                    return np.column_stack([np.ones(len(f)), *[f[c].to_numpy(float) for c in cols]])

                bb = np.linalg.lstsq(X(a), np.log(ya**2 + c), rcond=None)[0]
                sa, sb = np.exp(X(a) @ bb / 2), np.exp(X(b) @ bb / 2)
                mult = {q: float(np.quantile(ya / sa, t)) for q, t in ms.QY.items()}
                loss = np.mean([ms.pinball(yb, mult[q] * sb, t) for q, t in ms.QY.items()], axis=0)
                cover = float(np.mean((yb >= mult["p10"] * sb) & (yb <= mult["p90"] * sb)))
                losses[name] = loss
                res[name] = {"pinball": round(float(loss.mean()), 4), "coverage_p10_p90": round(cover, 3)} | (
                    {"implied_coef": round(float(bb[-1]), 3)} if "log_iv" in cols else {}
                )
            months = [str(d)[:7] for d in b["session_date"]]
            res["plus_implied_vs_recal"] = ms.ci(losses["mv01_plus_implied"] - losses["mv01_recal"], months)
            res["implied_only_vs_recal"] = ms.ci(losses["implied_only"] - losses["mv01_recal"], months)
            out.append(res)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["estimate", "fetch", "analyse", "compare"])
    ap.add_argument("--datasets", default="")
    ap.add_argument("--symbol", default="NVDA")
    ap.add_argument("--from", dest="start", default="2025-12-05")
    ap.add_argument("--to", dest="end", default="2026-12-04")
    ap.add_argument("--max-usd", type=float, default=0.0)
    ap.add_argument("--yes", action="store_true")
    x = ap.parse_args()
    a, b = date.fromisoformat(x.start), date.fromisoformat(x.end)
    res: Any
    if x.action == "analyse":
        res = analyse(x.symbol, a, b)
    elif x.action == "compare":
        res = compare(x.symbol, [d for d in x.datasets.split(",") if d])
    else:
        c, reqs = _client(), requests(x.symbol, a, b)
        res = estimate(c, reqs) if x.action == "estimate" else fetch(c, x.symbol, reqs, x.max_usd, x.yes)
    print(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
