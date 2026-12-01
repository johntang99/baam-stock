"""Backtest runs and the signal gate (config/gates/signal-0.1.yaml; roadmap-0.3 §2.2; DP 6.05-6.07; AC-71, AC-72;
OQ-76).

run_backtest(): definition -> horizon dataset frame for its securities (bars, fundamentals, events available by
as_of) -> walk-forward out-of-sample forecasts -> the engine with the definition's rules and cost model -> the gate
-> one immutable backtest_runs row, its trades and its daily performance (mode backtest, ref = the run). A draft that
passes becomes `backtested`; nothing else changes status here, and nothing trades.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sr.backtest.costs import CostModel
from sr.backtest.engine import BacktestResult, simulate
from sr.backtest.walkforward import oos_forecasts
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.gate import GateOutcome
from sr.ids import new_id
from sr.timeguard import ensure_utc


def gate_cfg(version: str = "signal-0.1") -> dict[str, Any]:
    c = dict(load(f"gates/{version}"))
    if c["gate_config_version"] != version:
        raise ValueError("gate config version mismatch")
    return c


def apply_signal_gate(metrics: dict[str, Any], version: str = "signal-0.1") -> GateOutcome:
    c = gate_cfg(version)
    g = c["backtest"]
    failed = []
    if metrics.get("oos_sessions", 0) < int(g["oos_sessions_min"]):
        failed.append(f"oos_sessions_lt_{g['oos_sessions_min']}")
    if (metrics.get("n_trades") or 0) < int(g["min_trades"]):
        failed.append(f"trades_lt_{g['min_trades']}")
    lo = (metrics.get("mean_daily_return_ci95") or [None, None])[0]
    if lo is None or lo != lo or lo <= float(g["excess_return_ci_lower_gt"]):
        failed.append("excess_return_ci_lower_not_above_0")
    if float(metrics.get("max_drawdown_pct") or 0) > float(g["max_drawdown_pct"]):
        failed.append(f"max_drawdown_gt_{g['max_drawdown_pct']:g}pct")
    if float(metrics.get("avg_daily_turnover") or 0) > float(g["max_avg_daily_turnover"]):
        failed.append("turnover_too_high")
    if float(metrics.get("max_adv_participation") or 0) > float(g["max_adv_participation"]):
        failed.append("capacity_exceeded")
    meta = {"version": version, "paper_sessions_min": int(c["paper"]["paper_sessions_min"]),
            "require_distinct_reviewer": bool(c["approval"]["require_distinct_reviewer"]),
            "allow_solo_review": bool(c["approval"].get("allow_solo_review", False))}  # fmt: skip
    return GateOutcome("fail" if failed else "pass", failed, meta)


@dataclass(frozen=True)
class BacktestRun:
    backtest_run_id: str
    result: BacktestResult
    gate: GateOutcome
    reused: bool = False


def run_backtest(
    conn: Conn,
    definition_id: str,
    security_ids: list[str],
    start: date,
    end: date,
    as_of: datetime,
    seed: int = 20261130,
) -> BacktestRun:
    from sr.features.event_feats import event_times
    from sr.horizon.bars import load_bars, with_index
    from sr.horizon.dataset import build_frame
    from sr.horizon.fundamentals import load_pit
    from sr.snapshot.builder import benchmark_version
    from sr.train.train import _code_version

    d = conn.execute(
        "select * from signal_definitions where signal_definition_id = %s", (definition_id,)
    ).fetchone()
    if d is None:
        raise KeyError(definition_id)
    d = dict(d)
    rules = d["rules"]
    target = rules["entry"]["target"]
    costs = CostModel.load(d["cost_model_version"])
    sc = load("signals")
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    hashed = {"rules": rules, "costs": costs.cfg, "wf": sc["backtest"], "gate": gate_cfg(d["gate_config_version"]),
              "horizon": load("horizon")["version"], "securities": sorted(security_ids), "start": str(start), "end": str(end),
              "as_of": t.isoformat(), "seed": seed}  # fmt: skip
    config_hash = hashlib.sha256(json.dumps(hashed, sort_keys=True, default=str).encode()).hexdigest()
    key = f"bt|{definition_id}|{config_hash}"
    prior = conn.execute(
        "select backtest_run_id from backtest_runs where idempotency_key = %s", (key,)
    ).fetchone()
    weights: dict[str, dict[str, float]] = {}
    for s in security_ids:
        _, weights[s] = benchmark_version(conn, s, end)
    universe = sorted(set(security_ids) | {c for w in weights.values() for c in w})
    bars = with_index(load_bars(conn, universe, start, end, t))
    frame = build_frame(
        bars, weights, target, t, load_pit(conn, security_ids, t), event_times(conn, security_ids, t)
    )
    oos = oos_forecasts(frame, seed)
    idx = bars.pivot(index="session_date", columns="security_id", values="tr_index").sort_index()
    vol = bars.pivot(index="session_date", columns="security_id", values="volume").sort_index().astype(float)
    close = bars.pivot(index="session_date", columns="security_id", values="close").sort_index()
    g = gate_cfg(d["gate_config_version"])["backtest"]
    res = simulate(oos, idx, weights, rules, costs, int(sc["paper"]["max_open_positions"]), vol, close,
                   float(g["capacity_equity"]), seed, int(sc["backtest"]["bootstrap"]["n_resamples"]),
                   float(sc["backtest"]["bootstrap"]["ci"]))  # fmt: skip
    gate = apply_signal_gate(res.metrics, d["gate_config_version"])
    if prior is not None:
        return BacktestRun(str(prior["backtest_run_id"]), res, gate, True)
    bid = new_id("bt")
    folds = [{"fold": int(str(f)), "model_ref": str(g_["model_ref"].iloc[0]), "from": str(g_["session_date"].min()),
              "to": str(g_["session_date"].max())} for f, g_ in oos.groupby("fold")] if len(oos) else []  # fmt: skip
    conn.execute(
        """insert into backtest_runs (backtest_run_id, signal_definition_id, cost_model_version, data_range, folds,
               config_hash, code_version, status, metrics, gate_config_version, gate_result, failed_conditions,
               idempotency_key)
           values (%s, %s, %s, %s, %s, %s, %s, 'completed', %s, %s, %s::gate_result, %s, %s)""",
        (bid, definition_id, costs.version, jsonb({"start": str(start), "end": str(end), "as_of": t.isoformat(),
         "securities": security_ids}), jsonb(folds), config_hash, _code_version(), jsonb(res.metrics | {"gate": gate.meta}),
         d["gate_config_version"], gate.result, gate.failed_conditions, key),
    )  # fmt: skip
    with (
        conn.cursor() as cur,
        cur.copy(
            "copy backtest_trades (backtest_run_id, seq, security_id, direction, entry_session, exit_session, weight, "
            "gross_ret_pp, basket_ret_pp, cost_pp, net_ret_pp, exit_reason, model_ref) from stdin"
        ) as cp,
    ):
        for i, tr in enumerate(res.trades):
            cp.write_row([bid, i, tr.security_id, tr.direction, tr.entry_session, tr.exit_session, tr.weight_pct,
                          round(tr.gross_ret_pp, 9), round(tr.basket_ret_pp, 9), round(tr.cost_pp, 9), round(tr.net_ret_pp, 9),
                          tr.exit_reason, tr.model_ref])  # fmt: skip
    with (
        conn.cursor() as cur,
        cur.copy(
            "copy signal_performance (signal_definition_id, mode, session_date, ref_id, daily_net_return, equity, drawdown, "
            "n_open, turnover, computed_at) from stdin"
        ) as cp,
    ):
        for r in res.daily.to_dict("records"):
            cp.write_row([definition_id, "backtest", r["session_date"], bid, float(r["daily_net_return"]), float(r["equity"]),
                          float(r["drawdown"]), int(r["n_open"]), float(r["turnover"]), t])  # fmt: skip
    if gate.result == "pass" and d["status"] == "draft":
        conn.execute(
            "update signal_definitions set status = 'backtested' where signal_definition_id = %s",
            (definition_id,),
        )
        conn.execute(
            "insert into audit_log (audit_id, actor, action, object_type, object_id, detail) values (%s, 'system:backtest', "
            "'signal_backtested', 'signal_definition', %s, %s)",
            (new_id("alog"), definition_id, jsonb({"backtest_run_id": bid})),
        )
    return BacktestRun(bid, res, gate)
