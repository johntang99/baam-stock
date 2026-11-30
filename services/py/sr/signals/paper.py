"""Paper trading (roadmap-0.3 §2.2 ④, §0A.2 clock ③; contract-1.1 paper_*; DP 6.06-6.07; AC-73, AC-74; OQ-76).

run_paper_session(definition, D), after the 16:30 horizon forecasts of D:
1. fills: open market-on-close orders for sessions <= D whose official close is available are filled at that close
   (an official-close reference quote is kept); the modelled cost comes from the cost model, the realised one adds
   the gap between the close and the last NBBO mid before it when such a quote exists; an entry opens a position, an
   exit closes one (net relative return = signed return vs the basket over entry -> exit close, minus round-trip cost);
2. exits: each open position is checked on D's close (stop / take / holding limit / invalidation) -> an exit order
   for the next close;
3. entries: the D forecasts of the PINNED models -> one signal per security (enter or no_entry, with every reason
   and the forecast ids) -> an entry order for the next close;
4. performance: D's net return, equity, drawdown, open positions and turnover (mode paper, ref 'paper'); after
   `deviation.min_sessions` sessions the paper record is compared with the latest passing backtest (`deviation`).
Everything is idempotent per (definition, session); forecasts and settlements are only read. Refused while
`signals.paper_enabled` is false. No order ever leaves this process.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from sr.backtest.costs import CostModel
from sr.calendar import get_calendar
from sr.config import load
from sr.db import Conn, jsonb
from sr.eval.bootstrap import resample_indices
from sr.horizon.bars import load_bars, with_index
from sr.horizon.features import publish_at
from sr.horizon.settle import _close_quote
from sr.ids import new_id
from sr.signals.rules import Context, blocked, decide, exit_reason
from sr.timeguard import ensure_utc

ACTIVE = ("paper", "pending_approval", "approved")


def _one(conn: Conn, sql: str, args: tuple[Any, ...]) -> dict[str, Any]:
    r = conn.execute(sql, args).fetchone()
    assert r is not None
    return dict(r)


@dataclass(frozen=True)
class PaperResult:
    session_date: date
    fills: int
    signals: int
    entries: int
    exits: int
    daily_net_return: float
    deviation: dict[str, Any] | None


def _next(d: date) -> date:
    cal = get_calendar()
    x = d + timedelta(days=1)
    while not cal.session(x).is_open:
        x += timedelta(days=1)
    return x


def _prev(d: date) -> date:
    return get_calendar().previous_open_session(d).session_date


def _weights(conn: Conn, sec: str, d: date) -> dict[str, float]:
    from sr.snapshot.builder import benchmark_version

    return benchmark_version(conn, sec, d)[1]


def _rel(conn: Conn, sec: str, a: date, b: date, now: datetime) -> float | None:
    """Relative return (fraction) of sec vs its basket from close a to close b, from bars available by now."""
    from sr.horizon.labels import relative_pp

    w = _weights(conn, sec, b)
    bars = load_bars(conn, [sec, *w], a, b, now)
    if bars.empty:
        return None
    r = relative_pp(
        with_index(bars).pivot(index="session_date", columns="security_id", values="tr_index"), sec, w, a, b
    )
    return None if r is None else r[2] / 100


def _context(conn: Conn, d: dict[str, Any], pred: dict[str, Any], now: datetime) -> Context:
    from sr.features.event_feats import event_times

    pub = pred["published_at"]
    sn = conn.execute("select data_quality::text q from security_state_snapshots s join prediction_runs r using (snapshot_id) "
                      "where r.run_id = %s", (pred["run_id"],)).fetchone()  # fmt: skip
    ev = event_times(conn, [pred["security_id"]], pub)
    since = publish_at(_prev(pub.date()))
    known = list(pd.to_datetime(ev["known_at"], utc=True)) if len(ev) else []
    ts_pub, ts_since = pd.Timestamp(pub), pd.Timestamp(since)
    live = all(conn.execute("select 1 from model_deployments where to_model_version_id = %s and state = 'active'", (m,)).fetchone()
               for m in d["input_model_version_ids"])  # fmt: skip
    drift = conn.execute("select 1 from alerts where kind = 'drift' and resolved_at is null and ref like any(%s)",
                         ([f"%|{m}" for m in d["input_model_version_ids"]],)).fetchone()  # fmt: skip
    return Context(
        data_quality=sn["q"] if sn else "failed",
        event_count_5d=float(sum(ts_pub - timedelta(days=7) < k <= ts_pub for k in known)),
        new_event=any(ts_since < k <= ts_pub for k in known),
        model_live=live,
        drift_alert=drift is not None,
    )


def _order(
    conn: Conn,
    signal_id: str,
    sec: str,
    side: str,
    weight: float,
    session: date,
    reason: str,
    key: str,
    now: datetime,
) -> bool:
    r = conn.execute(
        """insert into paper_orders (paper_order_id, signal_id, security_id, side, order_type, weight, session_date, created_at,
               reason, idempotency_key) values (%s, %s, %s, %s::order_side, 'moc', %s, %s, %s, %s, %s)
           on conflict (idempotency_key) do nothing returning paper_order_id""",
        (new_id("po"), signal_id, sec, side, weight, session, now, reason, key),
    ).fetchone()  # fmt: skip
    return r is not None


def _fill_orders(
    conn: Conn, d: dict[str, Any], session: date, now: datetime, costs: CostModel, hedged: bool
) -> int:
    n = 0
    orders = conn.execute(
        """select o.*, s.direction::text dir from paper_orders o join signals s using (signal_id)
            where s.signal_definition_id = %s and o.status = 'open' and o.session_date <= %s order by o.session_date, o.paper_order_id""",
        (d["signal_definition_id"], session),
    ).fetchall()
    for o in orders:
        bars = load_bars(conn, [o["security_id"]], o["session_date"], o["session_date"], now)
        if bars.empty:
            continue
        bar = {str(k): v for k, v in bars.iloc[0].to_dict().items()}
        entry = o["reason"] == "entry"
        modeled = (
            costs.entry_bp(o["security_id"], o["dir"], hedged)
            if entry
            else (
                costs.round_trip_bp(o["security_id"], o["dir"], hedged, 0)
                - costs.entry_bp(o["security_id"], o["dir"], hedged)
            )
        )
        mid = conn.execute(
            """select mid from reference_quotes where security_id = %s and price_type = 'nbbo_mid' and quote_ts <= %s
                order by quote_ts desc limit 1""", (o["security_id"], bar["official_close_ts"])).fetchone()  # fmt: skip
        extra = abs(float(bar["close"]) / float(mid["mid"]) - 1) * 1e4 if mid and mid["mid"] else 0.0
        qid = _close_quote(conn, bar, "src_fixture_synthetic")
        conn.execute(
            """insert into paper_fills (paper_fill_id, paper_order_id, fill_ts, price, weight, cost_bp, modeled_cost_bp,
                   reference_quote_id) values (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (new_id("pf"), o["paper_order_id"], bar["official_close_ts"], float(bar["close"]), float(o["weight"]),
             round(modeled + extra, 6), round(modeled, 6), qid),
        )  # fmt: skip
        conn.execute(
            "update paper_orders set status = 'filled' where paper_order_id = %s", (o["paper_order_id"],)
        )
        if entry:
            conn.execute(
                """insert into paper_positions (paper_position_id, signal_definition_id, signal_id, security_id, direction, weight,
                       entry_session, entry_price, hedged) values (%s, %s, %s, %s, %s::trade_direction, %s, %s, %s, %s)""",
                (new_id("pp"), d["signal_definition_id"], o["signal_id"], o["security_id"], o["dir"], float(o["weight"]),
                 o["session_date"], float(bar["close"]), hedged),
            )  # fmt: skip
            conn.execute("update signals set state = 'filled' where signal_id = %s", (o["signal_id"],))
        else:
            p = _one(conn, "select * from paper_positions where signal_id = %s", (o["signal_id"],))
            rel = _rel(conn, p["security_id"], p["entry_session"], o["session_date"], now) or 0.0
            sign = 1 if p["direction"] == "long" else -1
            held = get_calendar().sessions_between(p["entry_session"], o["session_date"])
            net = sign * rel * 100 - costs.round_trip_bp(p["security_id"], p["direction"], hedged, held) / 100
            conn.execute(
                """update paper_positions set status = 'closed', exit_session = %s, exit_price = %s, exit_reason = %s,
                       net_ret_pp = %s where paper_position_id = %s""",
                (o["session_date"], float(bar["close"]), o["reason"].removeprefix("exit:"), round(net, 9), p["paper_position_id"]),
            )  # fmt: skip
        n += 1
    return n


def run_paper_session(conn: Conn, definition_id: str, session: date, now: datetime) -> PaperResult:
    sc = load("signals")
    if not sc["paper_enabled"]:
        raise PermissionError("signals.paper_enabled is false: paper trading is off (turned on by a person)")
    d = conn.execute(
        "select * from signal_definitions where signal_definition_id = %s", (definition_id,)
    ).fetchone()
    if d is None or d["status"] not in ACTIVE:
        raise ValueError(f"{definition_id} is not in paper trading")
    d = dict(d)
    t = ensure_utc(now, "now").to_pydatetime()
    rules, costs = d["rules"], CostModel.load(d["cost_model_version"])
    hedged = rules["direction"]["hedge"] == "basket"
    nxt = _next(session)
    fills = _fill_orders(conn, d, session, t, costs, hedged)
    # 2 · exits checked on the close of `session`
    exits = 0
    for p in conn.execute("select p.*, s.stop_rel_pp, s.take_rel_pp, s.max_hold_sessions, s.prediction_ids from paper_positions p "
                          "join signals s using (signal_id) where p.signal_definition_id = %s and p.status = 'open' "
                          "and p.entry_session <= %s", (definition_id, session)).fetchall():  # fmt: skip
        if conn.execute(
            "select 1 from paper_orders where signal_id = %s and reason like 'exit:%%'", (p["signal_id"],)
        ).fetchone():
            continue
        rel = _rel(conn, p["security_id"], p["entry_session"], session, t)
        if rel is None:
            continue
        sign = 1 if p["direction"] == "long" else -1
        held = get_calendar().sessions_between(p["entry_session"], session)
        live_ctx = Context(model_live=all(conn.execute("select 1 from model_deployments where to_model_version_id = %s and state = 'active'",
                                                       (m,)).fetchone() for m in d["input_model_version_ids"]))  # fmt: skip
        inv = [x for x in blocked(rules, live_ctx) if x == "model_not_live"]
        why = exit_reason(
            sign * rel * 100,
            held,
            float(p["stop_rel_pp"]),
            float(p["take_rel_pp"]),
            int(p["max_hold_sessions"]),
            inv,
        )
        if why:
            exits += _order(conn, p["signal_id"], p["security_id"], "sell" if p["direction"] == "long" else "buy", float(p["weight"]),
                            nxt, f"exit:{why}", f"exit|{p['paper_position_id']}", t)  # fmt: skip
            # the exit is also published as a signal: the trader service (Phase 7) reads signals, never the paper book
            conn.execute(
                """insert into signals (signal_id, signal_definition_id, security_id, session_date, generated_at, action, direction,
                       prediction_ids, reasons, state, idempotency_key)
                   values (%s, %s, %s, %s, %s, 'exit', %s::trade_direction, '{}', %s, 'open', %s)
                   on conflict (idempotency_key) do nothing""",
                (new_id("sig"), definition_id, p["security_id"], session, t, p["direction"],
                 jsonb({"exit": why, "entry_signal_id": p["signal_id"]}), f"exit|{p['signal_id']}"),
            )  # fmt: skip
    # 3 · entries from the pinned models' forecasts of `session`
    target_row = f"tgt_{rules['entry']['target']}_v1"
    preds = conn.execute(
        """select p.*, r.model_version_id from predictions p join prediction_runs r using (run_id)
            where p.target_row_id = %s and p.published_at = %s and r.model_version_id = any(%s)
              and p.shadow_of_prediction_id is null order by p.security_id""",
        (target_row, publish_at(session), d["input_model_version_ids"]),
    ).fetchall()
    n_open = _one(conn, "select count(*) n from paper_positions where signal_definition_id = %s and status = 'open'",
                          (definition_id,))["n"]  # fmt: skip
    pending = _one(conn, """select count(*) n from paper_orders o join signals s using (signal_id) where s.signal_definition_id = %s
                              and o.status = 'open' and o.reason = 'entry'""", (definition_id,))["n"]  # fmt: skip
    n_sig = entries = 0
    for pr in preds:
        pr = dict(pr)
        ctx = _context(conn, d, pr, t)
        dec = decide(
            rules,
            pr["probabilities"] if pr["status"] != "abstained" else None,
            pr["sigma_hat_pp"] and float(pr["sigma_hat_pp"]),
            ctx,
        )
        busy = conn.execute("select 1 from paper_positions where signal_definition_id = %s and security_id = %s and status = 'open'",
                            (definition_id, pr["security_id"])).fetchone()  # fmt: skip
        reasons = dict(dec.reasons)
        action = dec.action
        if action == "enter" and (busy or n_open + pending >= int(sc["paper"]["max_open_positions"])):
            action, reasons = (
                "no_entry",
                reasons | {"blocked": ["position_open" if busy else "max_open_positions"]},
            )
        sid = new_id("sig")
        row = conn.execute(
            """insert into signals (signal_id, signal_definition_id, security_id, session_date, generated_at, action, direction,
                   size_pct, stop_rel_pp, take_rel_pp, max_hold_sessions, prediction_ids, reasons, state, idempotency_key)
               values (%s, %s, %s, %s, %s, %s::signal_action, %s::trade_direction, %s, %s, %s, %s, %s, %s, %s::signal_state, %s)
               on conflict (idempotency_key) do nothing returning signal_id""",
            (sid, definition_id, pr["security_id"], session, t, action, dec.direction if action == "enter" else None,
             dec.size_pct if action == "enter" else None, dec.stop_rel_pp if action == "enter" else None,
             dec.take_rel_pp if action == "enter" else None, dec.max_hold_sessions if action == "enter" else None,
             [pr["prediction_id"]], jsonb(reasons), "open" if action == "enter" else "expired",
             f"{definition_id}|{pr['security_id']}|{session.isoformat()}"),
        ).fetchone()  # fmt: skip
        if row is None:
            continue
        n_sig += 1
        if action == "enter":
            assert dec.size_pct is not None
            entries += _order(conn, sid, pr["security_id"], "buy" if dec.direction == "long" else "sell", dec.size_pct, nxt,
                              "entry", f"entry|{sid}", t)  # fmt: skip
            pending += 1
    # 4 · performance of `session`
    r_day = 0.0
    prev_s = _prev(session)
    for p in conn.execute(
        """select * from paper_positions where signal_definition_id = %s and entry_session < %s
              and (status = 'open' or exit_session >= %s)""", (definition_id, session, session)).fetchall():  # fmt: skip
        rel = _rel(conn, p["security_id"], prev_s, session, t)
        if rel is not None:
            r_day += float(p["weight"]) / 100 * (1 if p["direction"] == "long" else -1) * rel
    day_fills = conn.execute(
        """select f.cost_bp, f.weight from paper_fills f join paper_orders o using (paper_order_id) join signals s using (signal_id)
            where s.signal_definition_id = %s and o.session_date = %s""", (definition_id, session)).fetchall()  # fmt: skip
    r_day -= sum(float(f["weight"]) / 100 * float(f["cost_bp"]) / 1e4 for f in day_fills)
    turnover = sum(float(f["weight"]) / 100 * (2 if hedged else 1) for f in day_fills)
    last = conn.execute("""select equity, drawdown, session_date from signal_performance where signal_definition_id = %s and mode = 'paper'
                           and session_date < %s order by session_date desc limit 1""", (definition_id, session)).fetchone()  # fmt: skip
    peak_eq = _one(conn, "select max(equity) m from signal_performance where signal_definition_id = %s and mode = 'paper' "
                           "and session_date < %s", (definition_id, session))["m"]  # fmt: skip
    eq = (float(last["equity"]) if last else 1.0) * (1 + r_day)
    dd = min(0.0, eq / max(float(peak_eq or 1.0), eq) - 1)
    n_open_now = _one(conn, "select count(*) n from paper_positions where signal_definition_id = %s and status = 'open'",
                              (definition_id,))["n"]  # fmt: skip
    dev = deviation(conn, definition_id, session, r_day)
    conn.execute("delete from signal_performance where signal_definition_id = %s and mode = 'paper' and session_date = %s",
                 (definition_id, session))  # fmt: skip
    conn.execute(
        """insert into signal_performance (signal_definition_id, mode, session_date, ref_id, daily_net_return, equity, drawdown,
               n_open, turnover, deviation, computed_at) values (%s, 'paper', %s, 'paper', %s, %s, %s, %s, %s, %s, %s)""",
        (definition_id, session, r_day, eq, dd, n_open_now, turnover, jsonb(dev) if dev else None, t),
    )  # fmt: skip
    return PaperResult(session, fills, n_sig, entries, exits, r_day, dev)


def deviation(conn: Conn, definition_id: str, session: date, today: float) -> dict[str, Any] | None:
    """Paper vs the latest passing backtest: the paper mean daily return must sit inside the backtest's bootstrap band
    for a record of the same length (month blocks), and realised costs within `max_cost_gap_bp` of the model."""
    c = load("signals")["paper"]["deviation"]
    rows = conn.execute("""select daily_net_return from signal_performance where signal_definition_id = %s and mode = 'paper'
                           and session_date < %s order by session_date""", (definition_id, session)).fetchall()  # fmt: skip
    paper = [float(r["daily_net_return"]) for r in rows] + [today]
    if len(paper) < int(c["min_sessions"]):
        return None
    bt = conn.execute("""select backtest_run_id from backtest_runs where signal_definition_id = %s and gate_result = 'pass'
                         order by created_at desc limit 1""", (definition_id,)).fetchone()  # fmt: skip
    if bt is None:
        return {"ok": False, "reason": "no passing backtest"}
    series = conn.execute("""select session_date, daily_net_return from signal_performance where signal_definition_id = %s
                             and mode = 'backtest' and ref_id = %s order by session_date""",
                          (definition_id, bt["backtest_run_id"])).fetchall()  # fmt: skip
    x = np.asarray([float(r["daily_net_return"]) for r in series])
    months = [str(r["session_date"])[:7] for r in series]
    rng = np.random.default_rng(20261130)
    n = len(paper)
    means = []
    for _ in range(1000):
        ix = resample_indices(months, rng)[:n]
        means.append(float(x[ix].mean()))
    lvl = float(c["band"])
    lo, hi = float(np.quantile(means, (1 - lvl) / 2)), float(np.quantile(means, 1 - (1 - lvl) / 2))
    gap = _one(conn,
        """select avg(abs(f.cost_bp - f.modeled_cost_bp)) g from paper_fills f join paper_orders o using (paper_order_id)
            join signals s using (signal_id) where s.signal_definition_id = %s""", (definition_id,))["g"]  # fmt: skip
    pm = float(np.mean(paper))
    ok = lo <= pm <= hi and float(gap or 0) <= float(c["max_cost_gap_bp"])
    return {"ok": ok, "paper_sessions": n, "paper_mean_daily": pm, "band": [lo, hi], "cost_gap_bp": float(gap or 0),
            "backtest_run_id": bt["backtest_run_id"]}  # fmt: skip
