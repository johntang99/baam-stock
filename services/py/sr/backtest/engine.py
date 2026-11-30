"""Backtest engine on daily official closes (roadmap-0.3 §2.1-2.2; DP 6.05; AC-70, AC-72; OQ-76).

For every out-of-sample forecast (security x session D, published 16:30 D) the signal rules decide; an entry is
filled market-on-close at D+1 (the forecast window's start). An open position is checked on each close t: stop /
take / invalidation trigger an exit at the next close; the holding limit exits at the close `max_hold` sessions after
entry. One position per security at a time, at most `max_open_positions` at once.
P&L is RELATIVE to the peer basket (the hedged view the forecasts make; for an unhedged rule it is the excess over
holding the basket), signed by direction; costs from the cost model are charged on the entry and exit days and borrow
per day held. Daily portfolio return = sum(weight x signed relative daily return) - costs, in fractions of equity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from sr.backtest.costs import CostModel
from sr.eval.bootstrap import index_bootstrap
from sr.signals.rules import Context, decide, exit_reason


@dataclass
class Trade:
    security_id: str
    direction: str
    entry_session: Any
    exit_session: Any
    weight_pct: float
    gross_ret_pp: float
    basket_ret_pp: float
    cost_pp: float
    net_ret_pp: float
    exit_reason: str
    model_ref: str


@dataclass(frozen=True)
class BacktestResult:
    trades: list[Trade]
    daily: pd.DataFrame  # session_date, daily_net_return, equity, drawdown, n_open, turnover
    metrics: dict[str, Any]


def _rel_series(idx: pd.DataFrame, sec: str, w: dict[str, float]) -> tuple[pd.Series, pd.Series]:
    """Daily relative return (fraction) of the security vs its basket, and the basket's daily return."""
    r = idx.pct_change()
    ws = pd.Series(w) / sum(w.values())
    basket = (r[list(ws.index)] * ws).sum(axis=1, min_count=len(ws))
    return (r[sec] - basket), basket


def simulate(
    oos: pd.DataFrame,
    idx: pd.DataFrame,
    weights: dict[str, dict[str, float]],
    rules: dict[str, Any],
    costs: CostModel,
    max_open: int,
    volume: pd.DataFrame | None = None,
    close: pd.DataFrame | None = None,
    capacity_equity: float = 1_000_000.0,
    seed: int = 20261130,
    n_resamples: int = 2000,
    ci: float = 0.95,
) -> BacktestResult:
    days = list(idx.index)
    pos_of = {d: i for i, d in enumerate(days)}
    rel = {s: _rel_series(idx, s, w)[0] for s, w in weights.items()}
    bask = {s: _rel_series(idx, s, w)[1] for s, w in weights.items()}
    hedged = rules["direction"]["hedge"] == "basket"
    fc = {(r["security_id"], r["session_date"]): r for r in oos.to_dict("records")}
    oos_days = sorted({d for _, d in fc if d in pos_of})
    if not oos_days:
        return BacktestResult([], pd.DataFrame(), {"oos_sessions": 0})
    first, last = pos_of[oos_days[0]], pos_of[oos_days[-1]]
    daily = np.zeros(len(days))
    turnover = np.zeros(len(days))
    n_open = np.zeros(len(days), dtype=int)
    open_pos: dict[str, dict[str, Any]] = {}
    trades: list[Trade] = []
    max_part = 0.0
    adv = (volume * close).rolling(20).mean() if volume is not None and close is not None else None
    for i in range(first, min(last + 1, len(days) - 1)):
        d = days[i]
        # 1 · positions: daily P&L for close d, exits checked on close d (executed at the next close)
        for s, p in list(open_pos.items()):
            if i > p["entry_i"]:
                r = float(rel[s].iloc[i])
                if not math.isnan(r):
                    sign = 1 if p["direction"] == "long" else -1
                    daily[i] += p["weight"] / 100 * sign * r
                    p["cum"] = (1 + p["cum"]) * (1 + sign * r) - 1
                    p["basket"] = (1 + p["basket"]) * (1 + float(bask[s].iloc[i])) - 1
            if p.get("exit_i") == i:
                held = i - p["entry_i"]
                cost_pp = costs.round_trip_bp(s, p["direction"], hedged, held) / 100
                exit_cost = (
                    costs.round_trip_bp(s, p["direction"], hedged, held)
                    - costs.entry_bp(s, p["direction"], hedged)
                ) / 1e4
                daily[i] -= p["weight"] / 100 * exit_cost
                turnover[i] += p["weight"] / 100 * (2 if hedged else 1)
                trades.append(Trade(s, p["direction"], days[p["entry_i"]], d, p["weight"], p["cum"] * 100,
                                    p["basket"] * 100, cost_pp, p["cum"] * 100 - cost_pp, p["reason"], p["model_ref"]))  # fmt: skip
                del open_pos[s]
                continue
            if "exit_i" not in p and i >= p["entry_i"]:
                held = i - p["entry_i"]
                why = exit_reason(p["cum"] * 100, held, p["stop"], p["take"], p["max_hold"] - 1)
                if why is not None:
                    p["exit_i"], p["reason"] = i + 1, why if why != "max_hold" else "max_hold"
        # 2 · new signals at 16:30 d -> entries at the next close
        for s in weights:
            r0 = fc.get((s, d))
            if r0 is None or s in open_pos or len(open_pos) >= max_open:
                continue
            dec = decide(
                rules,
                r0["probabilities"],
                r0["sigma_hat_pp"],
                Context(event_count_5d=float(r0["event_count_5d"])),
            )
            if dec.action != "enter" or i + 1 >= len(days):
                continue
            assert (
                dec.size_pct is not None
                and dec.stop_rel_pp is not None
                and dec.take_rel_pp is not None
                and dec.max_hold_sessions is not None
            )
            e = i + 1
            entry_cost = costs.entry_bp(s, dec.direction or "long", hedged) / 1e4
            daily[e] -= dec.size_pct / 100 * entry_cost
            turnover[e] += dec.size_pct / 100 * (2 if hedged else 1)
            open_pos[s] = {"direction": dec.direction, "weight": dec.size_pct, "entry_i": e, "cum": 0.0, "basket": 0.0,
                           "stop": dec.stop_rel_pp, "take": dec.take_rel_pp, "max_hold": dec.max_hold_sessions,
                           "model_ref": str(r0["model_ref"])}  # fmt: skip
            if (
                adv is not None
                and s in adv.columns
                and not math.isnan(float(adv[s].iloc[i]))
                and float(adv[s].iloc[i]) > 0
            ):
                max_part = max(max_part, dec.size_pct / 100 * capacity_equity / float(adv[s].iloc[i]))
        n_open[i] = len(open_pos)
    span = slice(first + 1, min(last + 1, len(days) - 1))
    sd = days[span]
    dr = daily[span]
    eq = np.cumprod(1 + dr)
    dd = eq / np.maximum.accumulate(eq) - 1
    frame = pd.DataFrame({"session_date": sd, "daily_net_return": dr, "equity": eq, "drawdown": np.minimum(dd, 0),
                          "n_open": n_open[span], "turnover": turnover[span]})  # fmt: skip
    months = [str(x)[:7] for x in sd]
    est, lo, hi = (
        index_bootstrap(len(dr), months, lambda ix: float(dr[ix].mean()), seed, n_resamples, ci)
        if len(dr)
        else (float("nan"),) * 3
    )
    net = [t.net_ret_pp for t in trades]
    metrics = {
        "oos_sessions": len(sd), "oos_from": str(sd[0]) if len(sd) else None, "oos_to": str(sd[-1]) if len(sd) else None,
        "n_trades": len(trades), "hit_rate": float(np.mean([x > 0 for x in net])) if net else None,
        "mean_daily_return": float(est), "mean_daily_return_ci95": [float(lo), float(hi)],
        "ann_return": float(np.mean(dr) * 252) if len(dr) else None,
        "ann_vol": float(np.std(dr) * math.sqrt(252)) if len(dr) else None,
        "sharpe": float(np.mean(dr) / np.std(dr) * math.sqrt(252)) if len(dr) and np.std(dr) > 0 else None,
        "max_drawdown_pct": float(-dd.min() * 100) if len(dd) else 0.0, "total_return_pct": float((eq[-1] - 1) * 100) if len(eq) else 0.0,
        "avg_daily_turnover": float(turnover[span].mean()) if len(dr) else 0.0,
        "avg_hold_sessions": float(np.mean([pos_of[t.exit_session] - pos_of[t.entry_session] for t in trades])) if trades else None,
        "max_adv_participation": max_part, "cost_model_version": costs.version, "hedged": hedged,
        "mean_cost_pp": float(np.mean([t.cost_pp for t in trades])) if trades else None,
    }  # fmt: skip
    return BacktestResult(trades, frame, metrics)
