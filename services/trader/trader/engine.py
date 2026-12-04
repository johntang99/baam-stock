"""The trading loop (roadmap-0.3 §3.1-3.2; CLAUDE.md 交易执行; DP 7.05; AC-79, AC-80, AC-81, AC-82).

run_once(account, broker, now):
1. connection: a broker that is not reachable triggers the kill switch (`broker_disconnect`);
2. fills: new broker fills -> trading.fills, order status, an internal position snapshot;
3. automatic stops: the day's loss beyond the signed `max_daily_loss`, or `max_consecutive_rejects` broker rejects;
4. while the kill switch is active, or the mode is `off`: nothing more;
5. new signals of APPROVED definitions (research system, read only):
     alerts_7a   -> a reminder (direction, suggested size, stop / take, reasons, the forecasts);
     confirm_7b  -> order drafts that wait for a person's confirmation;
     auto_7c     -> orders, risk-checked and sent;
   confirmed 7b drafts are risk-checked and sent; drafts past the cutoff expire.
Every order is a market-on-close order for the session after the signal's session (the same rule as the paper book),
plus an opposite hedge leg in the whitelisted ETF when the definition trades relative positions.
Risk checks (independent of the research system): signed limits present, whitelist, a trading session before the
cutoff, not halted, order / position / gross exposure / orders-per-day limits; for NEW positions also the data
preconditions (recent daily bar, data quality, pinned model still live, no open drift alert). Exits are never blocked
by preconditions. Real orders: refused unless a `real` account, a signed mode with real_orders and the TRADER_REAL_ORDERS
flag set by a person all agree — and no real broker exists here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from trader.broker import (
    BrokerAdapter,
    BrokerDisconnected,
    BrokerOrder,
    BrokerRejected,
    RealOrdersDisabled,
    broker_name,
    last_closed_session,
)
from trader.controls import account, current_mode, kill_active, limits, trigger_kill
from trader.core import Conn, audit, config, cutoff, is_session, jsonb, new_id, next_session, previous_session

SYSTEM = "system:trader"


@dataclass
class RunReport:
    mode: str
    kill_active: bool = False
    disconnected: bool = False
    fills: int = 0
    reminders: int = 0
    drafts: int = 0
    submitted: int = 0
    risk_rejected: int = 0
    broker_rejected: int = 0
    expired: int = 0
    auto_stops: list[str] = field(default_factory=list)


def _price(conn: Conn, security_id: str, d: date) -> float | None:
    r = conn.execute(
        "select close from daily_bars where security_id = %s and session_date = %s order by bar_version desc limit 1",
        (security_id, d),
    ).fetchone()
    return None if r is None else float(r["close"])


def last_price(conn: Conn, security_id: str, now: datetime) -> float | None:
    r = conn.execute(
        """select close from daily_bars where security_id = %s and available_at <= %s
            order by session_date desc, bar_version desc limit 1""",
        (security_id, now),
    ).fetchone()
    return None if r is None else float(r["close"])


def internal_positions(conn: Conn, account_id: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in conn.execute(
        """select o.security_id, sum(case when o.side = 'buy' then f.qty else -f.qty end) q
             from trading.fills f join trading.orders o using (order_id) where o.account_id = %s group by o.security_id""",
        (account_id,),
    ).fetchall():
        if abs(float(r["q"])) > 1e-9:
            out[r["security_id"]] = float(r["q"])
    return out


def _snapshot_positions(
    conn: Conn, account_id: str, pos: dict[str, float], source: str, now: datetime
) -> None:
    for s, q in pos.items():
        conn.execute(
            "insert into trading.positions (position_snapshot_id, account_id, security_id, qty, source, as_of) values (%s, %s, %s, %s, %s, %s)",
            (new_id("tps"), account_id, s, q, source, now),
        )


def record_fills(conn: Conn, account_id: str, broker: BrokerAdapter, now: datetime) -> int:
    n = 0
    for f in broker.fills(now):
        o = conn.execute(
            "select order_id from trading.orders where account_id = %s and client_order_id = %s",
            (account_id, f.client_order_id),
        ).fetchone()
        if o is None:
            continue
        r = conn.execute(
            """insert into trading.fills (fill_id, order_id, broker_fill_id, qty, price, fee, filled_at, received_at)
               values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (order_id, broker_fill_id) do nothing returning fill_id""",
            (new_id("tfl"), o["order_id"], f.broker_fill_id, f.qty, f.price, f.fee, f.filled_at, now),
        ).fetchone()  # fmt: skip
        if r is None:
            continue
        conn.execute(
            "update trading.orders set status = 'filled', updated_at = %s where order_id = %s",
            (now, o["order_id"]),
        )
        audit(
            conn,
            account_id,
            SYSTEM,
            "order_filled",
            "order",
            o["order_id"],
            {"qty": f.qty, "price": f.price, "fee": f.fee},
        )
        n += 1
    if n:
        _snapshot_positions(conn, account_id, internal_positions(conn, account_id), "internal", now)
    return n


def preconditions(conn: Conn, sig: dict[str, Any], now: datetime) -> list[str]:
    """Data preconditions for opening a position (roadmap §3.2 数据前提)."""
    c = config()["preconditions"]
    why = []
    bar = conn.execute("select max(session_date) d from daily_bars where security_id = %s and available_at <= %s",
                       (sig["security_id"], now)).fetchone()  # fmt: skip
    limit_d = last_closed_session(now)
    for _ in range(int(c["max_bar_age_sessions"])):
        limit_d = previous_session(limit_d)
    if bar is None or bar["d"] is None or bar["d"] < limit_d:
        why.append("stale_daily_bar")
    snap = conn.execute("""select data_quality::text q from security_state_snapshots where security_id = %s and analysis_as_of <= %s
                           order by analysis_as_of desc limit 1""", (sig["security_id"], now)).fetchone()  # fmt: skip
    if snap is not None and snap["q"] in c["block_data_quality"]:
        why.append(f"data_quality_{snap['q']}")
    if c["pause_on_model_not_live"]:
        for m in sig["input_model_version_ids"]:
            if (
                conn.execute(
                    "select 1 from model_deployments where to_model_version_id = %s and state = 'active'",
                    (m,),
                ).fetchone()
                is None
            ):
                why.append("model_not_live")
                break
    if (
        c["pause_on_drift_alert"]
        and conn.execute(
            "select 1 from alerts where kind = 'drift' and resolved_at is null and ref like any(%s)",
            ([f"%|{m}" for m in sig["input_model_version_ids"]],),
        ).fetchone()
    ):
        why.append("drift_alert")
    return why


def risk_check(conn: Conn, account_id: str, lim: dict[str, Any] | None, o: dict[str, Any], opening: bool, sig: dict[str, Any] | None,
               now: datetime) -> list[str]:  # fmt: skip
    if lim is None:
        return ["no_signed_risk_limits"]
    why = []
    if o["security_id"] not in lim["whitelist"]:
        why.append("not_whitelisted")
    d = o["session_date"]
    if not is_session(d) or now >= cutoff(d):
        why.append("outside_session_or_after_cutoff")
    halted = conn.execute("""select market_state::text m from security_state_snapshots where security_id = %s and analysis_as_of <= %s
                             order by analysis_as_of desc limit 1""", (o["security_id"], now)).fetchone()  # fmt: skip
    if halted is not None and halted["m"] == "halted":
        why.append("halted")
    if float(o["notional_est"]) > float(lim["max_order_notional"]):
        why.append("order_notional_over_limit")
    pos = internal_positions(conn, account_id)
    px = last_price(conn, o["security_id"], now) or 0.0
    sign = 1 if o["side"] == "buy" else -1
    after = pos.get(o["security_id"], 0.0) + sign * float(o["qty"])
    if abs(after) * px > float(lim["max_position_notional"]) + 1e-6:
        why.append("position_over_limit")
    gross = (
        sum(abs(q) * (last_price(conn, s, now) or 0.0) for s, q in pos.items() if s != o["security_id"])
        + abs(after) * px
    )
    if gross > float(lim["max_gross_exposure"]) + 1e-6:
        why.append("gross_exposure_over_limit")
    sent = conn.execute("""select count(*) n from trading.orders where account_id = %s and session_date = %s
                           and status in ('submitted', 'filled')""", (account_id, d)).fetchone()  # fmt: skip
    if sent is not None and int(sent["n"]) >= int(lim["max_orders_per_day"]):
        why.append("orders_per_day_over_limit")
    if opening and sig is not None:
        why += preconditions(conn, sig, now)
    return why


def _qty(notional: float, px: float) -> float:
    """Shares for a notional; whole shares (rounded down) when the broker needs them (config whole_shares)."""
    if config().get("whole_shares", False) or broker_name() == "alpaca_paper":
        return float(int(notional / px))
    return round(notional / px, 6)


def _legs(
    conn: Conn, sig: dict[str, Any], equity: float, now: datetime, account_id: str
) -> list[dict[str, Any]]:
    hedge = config()["hedge_security"]
    hedged = sig["rules"]["direction"]["hedge"] == "basket"
    exec_day = (
        next_session(sig["session_date"])
        if int(config()["execution_lag_sessions"]) == 1
        else sig["session_date"]
    )
    if sig["action"] == "enter":
        px = last_price(conn, sig["security_id"], now)
        if px is None or px <= 0:
            return []
        notional = float(sig["size_pct"]) / 100 * equity
        qty = _qty(notional, px)
        if qty <= 0:
            return []
        side = "buy" if sig["direction"] == "long" else "sell"
        legs = [
            {
                "leg": "stock",
                "security_id": sig["security_id"],
                "side": side,
                "qty": qty,
                "notional": notional,
            }
        ]
        hp = last_price(conn, hedge, now)
        if hedged and hp and _qty(notional, hp) > 0:
            legs.append({"leg": "hedge", "security_id": hedge, "side": "sell" if side == "buy" else "buy",
                         "qty": _qty(notional, hp), "notional": notional})  # fmt: skip
    else:  # exit: close exactly what the entry signal's legs filled
        entry = sig["reasons"].get("entry_signal_id")
        legs = []
        for r in conn.execute(
            """select o.client_order_id, o.security_id, o.side::text side, coalesce(sum(f.qty), 0) q from trading.orders o
                 left join trading.fills f using (order_id) where o.account_id = %s and o.signal_id = %s group by 1, 2, 3""",
            (account_id, entry),
        ).fetchall():
            if float(r["q"]) > 0:
                leg = r["client_order_id"].rsplit("|", 1)[-1]
                px = last_price(conn, r["security_id"], now) or 0.0
                legs.append({"leg": leg, "security_id": r["security_id"], "side": "sell" if r["side"] == "buy" else "buy",
                             "qty": float(r["q"]), "notional": float(r["q"]) * px})  # fmt: skip
    return [lg | {"session_date": exec_day} for lg in legs]


def _new_order(conn: Conn, account_id: str, sig: dict[str, Any], lg: dict[str, Any], mode: str, real: bool, status: str,
               risk: dict[str, Any], now: datetime) -> str | None:  # fmt: skip
    oid = new_id("ord")
    r = conn.execute(
        """insert into trading.orders (order_id, account_id, signal_id, security_id, symbol, side, qty, order_type, notional_est,
               session_date, mode, real_order, status, risk_check, client_order_id, reason, created_at, updated_at)
           values (%s, %s, %s, %s, %s, %s::trading.order_side, %s, 'moc', %s, %s, %s::trading.trading_mode, %s,
                   %s::trading.order_status, %s, %s, %s, %s, %s)
           on conflict (client_order_id) do nothing returning order_id""",
        (oid, account_id, sig["signal_id"], lg["security_id"], lg["security_id"].removeprefix("sec_").upper(), lg["side"], lg["qty"],
         lg["notional"], lg["session_date"], mode, real, status, jsonb(risk), f"{account_id}|{sig['signal_id']}|{lg['leg']}",
         f"{sig['action']}:{lg['leg']}", now, now),
    ).fetchone()  # fmt: skip
    if r is None:
        return None
    audit(conn, account_id, SYSTEM, f"order_{status}", "order", oid,
          {"signal_id": sig["signal_id"], "leg": lg["leg"], "side": lg["side"], "qty": lg["qty"], "mode": mode, "risk": risk})  # fmt: skip
    return oid


def _send(
    conn: Conn, account_id: str, broker: BrokerAdapter, o: dict[str, Any], now: datetime, rep: RunReport
) -> None:
    try:
        bid = broker.submit(
            BrokerOrder(o["client_order_id"], o["security_id"], o["side"], float(o["qty"]), o["session_date"])
        )
    except BrokerRejected as e:
        conn.execute(
            "update trading.orders set status = 'broker_rejected', updated_at = %s where order_id = %s",
            (now, o["order_id"]),
        )
        audit(conn, account_id, SYSTEM, "order_broker_rejected", "order", o["order_id"], {"error": str(e)})
        rep.broker_rejected += 1
        return
    conn.execute("update trading.orders set status = 'submitted', broker_order_id = %s, updated_at = %s where order_id = %s",
                 (bid, now, o["order_id"]))  # fmt: skip
    audit(conn, account_id, SYSTEM, "order_sent", "order", o["order_id"], {"broker_order_id": bid})
    rep.submitted += 1


def _signals(conn: Conn, account_id: str, since: date) -> list[dict[str, Any]]:
    """Approved signals not yet handled; a REAL account skips anything approved solo (OQ-82: real money needs two people)."""
    return [dict(r) for r in conn.execute(
        """select s.*, d.rules, d.input_model_version_ids from signals s join signal_definitions d using (signal_definition_id)
            where d.status = 'approved' and s.action in ('enter', 'exit') and s.session_date >= %s
              and not exists (select 1 from trading.reminders r where r.account_id = %s and r.signal_id = s.signal_id)
              and not exists (select 1 from trading.orders o where o.account_id = %s and o.signal_id = s.signal_id)
              and (not %s or not exists (select 1 from solo_reviews v
                     where (v.object_type = 'signal_definition' and v.object_id = d.signal_definition_id)
                        or (v.object_type = 'model_version' and v.object_id = any(d.input_model_version_ids))))
            order by s.session_date, s.generated_at, s.signal_id""",
        (since, account_id, account_id, account(conn, account_id)["kind"] == "real"),
    ).fetchall()]  # fmt: skip


def _real_allowed(conn: Conn, account_id: str, broker: BrokerAdapter) -> bool:
    acct = account(conn, account_id)
    if acct["kind"] != "real" and broker.kind != "real":
        return False
    m = current_mode(conn, account_id)
    if not (
        acct["kind"] == "real"
        and broker.kind == "real"
        and m.real_orders
        and os.environ.get(str(config()["real_orders_env"])) == "1"
    ):
        raise RealOrdersDisabled(
            "real orders are off: a real account, a signed real_orders mode and the flag set by a person are all required"
        )
    return True


def run_once(
    conn: Conn, account_id: str, broker: BrokerAdapter, now: datetime, lookback_days: int = 10
) -> RunReport:
    real = _real_allowed(conn, account_id, broker)
    m = current_mode(conn, account_id)
    rep = RunReport(m.mode)
    lim = limits(conn, account_id)
    if not broker.connected():
        rep.disconnected = True
        if kill_active(conn, account_id) is None:
            trigger_kill(
                conn, account_id, "broker_disconnect", "broker connection lost", SYSTEM, None, at=now
            )
            rep.auto_stops.append("broker_disconnect")
        rep.kill_active = True
        return rep
    try:
        rep.fills = record_fills(conn, account_id, broker, now)
    except BrokerDisconnected:
        rep.disconnected = True
        trigger_kill(
            conn,
            account_id,
            "broker_disconnect",
            "broker connection lost while reading fills",
            SYSTEM,
            None,
            at=now,
        )
        rep.kill_active = True
        return rep
    # automatic stops
    if lim is not None and kill_active(conn, account_id) is None:
        # the day's change: the equity mark of the latest closed session vs the one before (marks are kept in the audit chain)
        latest = last_closed_session(now)
        cur = broker.equity(now)
        if _mark(conn, account_id, latest) is None:
            audit(conn, account_id, SYSTEM, "equity_mark", "session", latest.isoformat(), {"equity": cur})
        start = _mark(conn, account_id, previous_session(latest))
        if start is not None and start - cur >= float(lim["max_daily_loss"]):
            trigger_kill(conn, account_id, "daily_loss", f"loss {start - cur:.2f} >= {lim['max_daily_loss']}", SYSTEM, broker,
                         detail={"start_equity": start, "equity": cur}, at=now)  # fmt: skip
            rep.auto_stops.append("daily_loss")
        # counted since the latest resume: a person who resumed has seen the earlier rejects
        last = conn.execute(
            """select status::text s from trading.orders where account_id = %s and status in ('submitted', 'filled', 'broker_rejected')
                  and updated_at > coalesce((select max(at) from trading.kill_switch_events where account_id = %s and action = 'resume'), '-infinity')
                order by updated_at desc, order_id desc limit %s""",
            (account_id, account_id, int(lim["max_consecutive_rejects"])),
        ).fetchall()
        if (
            len(last) >= int(lim["max_consecutive_rejects"])
            and all(r["s"] == "broker_rejected" for r in last)
            and kill_active(conn, account_id) is None
        ):
            trigger_kill(
                conn,
                account_id,
                "consecutive_rejects",
                f"{len(last)} broker rejects in a row",
                SYSTEM,
                broker,
                at=now,
            )
            rep.auto_stops.append("consecutive_rejects")
    if kill_active(conn, account_id) is not None:
        rep.kill_active = True
        return rep
    if m.mode == "off":
        return rep
    equity = broker.equity(now)
    since = date.fromordinal(now.date().toordinal() - lookback_days)
    for sig in _signals(conn, account_id, since):
        if m.mode == "alerts_7a":
            legs = _legs(conn, sig, equity, now, account_id)
            conn.execute(
                """insert into trading.reminders (reminder_id, account_id, signal_id, security_id, payload, created_at)
                   values (%s, %s, %s, %s, %s, %s) on conflict (account_id, signal_id) do nothing""",
                (new_id("rem"), account_id, sig["signal_id"], sig["security_id"], jsonb({
                    "action": sig["action"], "direction": sig["direction"], "size_pct": float(sig["size_pct"] or 0),
                    "stop_rel_pp": sig["stop_rel_pp"] and float(sig["stop_rel_pp"]), "take_rel_pp": sig["take_rel_pp"] and float(sig["take_rel_pp"]),
                    "legs": [{k: (str(v) if k == "session_date" else v) for k, v in lg.items()} for lg in legs],
                    "reasons": sig["reasons"], "prediction_ids": sig["prediction_ids"],
                    "note": "Reminder (7a): team members decide for themselves; the system places no orders"}), now),
            )  # fmt: skip
            audit(
                conn,
                account_id,
                SYSTEM,
                "reminder_created",
                "signal",
                sig["signal_id"],
                {"security_id": sig["security_id"]},
            )
            rep.reminders += 1
            continue
        for lg in _legs(conn, sig, equity, now, account_id):
            if m.mode == "confirm_7b":
                if _new_order(conn, account_id, sig, lg, m.mode, real, "pending_confirmation", {}, now):
                    rep.drafts += 1
                continue
            o = {"security_id": lg["security_id"], "side": lg["side"], "qty": lg["qty"], "notional_est": lg["notional"],
                 "session_date": lg["session_date"]}  # fmt: skip
            why = risk_check(conn, account_id, lim, o, sig["action"] == "enter", sig, now)
            oid = _new_order(
                conn,
                account_id,
                sig,
                lg,
                m.mode,
                real,
                "risk_rejected" if why else "submitted",
                {"reasons": why},
                now,
            )
            if oid and why:
                rep.risk_rejected += 1
            elif oid:
                row = conn.execute("select * from trading.orders where order_id = %s", (oid,)).fetchone()
                assert row is not None
                _send_new(conn, account_id, broker, dict(row), now, rep)
    # 7b: confirmed drafts are checked and sent; rejected ones close; stale ones expire
    for o in conn.execute(
        """select o.*, a.decision::text decision, s.action::text action, s.security_id sig_sec, d.input_model_version_ids
             from trading.orders o join trading.trade_approvals a using (order_id) join signals s on s.signal_id = o.signal_id
             join signal_definitions d on d.signal_definition_id = s.signal_definition_id
            where o.account_id = %s and o.status = 'pending_confirmation'""",
        (account_id,),
    ).fetchall():
        o = dict(o)
        if o["decision"] == "reject":
            conn.execute(
                "update trading.orders set status = 'rejected_by_person', updated_at = %s where order_id = %s",
                (now, o["order_id"]),
            )
            continue
        why = risk_check(conn, account_id, lim, o, o["action"] == "enter",
                         {"security_id": o["sig_sec"], "input_model_version_ids": o["input_model_version_ids"]}, now)  # fmt: skip
        if why:
            conn.execute(
                "update trading.orders set status = 'risk_rejected', updated_at = %s where order_id = %s",
                (now, o["order_id"]),
            )
            audit(conn, account_id, SYSTEM, "order_risk_rejected", "order", o["order_id"], {"reasons": why})
            rep.risk_rejected += 1
        else:
            _send(conn, account_id, broker, o, now, rep)
    for o in conn.execute(
        "select order_id, session_date from trading.orders where account_id = %s and status = 'pending_confirmation'",
        (account_id,),
    ).fetchall():
        if now >= cutoff(o["session_date"]):
            conn.execute(
                "update trading.orders set status = 'expired', updated_at = %s where order_id = %s",
                (now, o["order_id"]),
            )
            rep.expired += 1
    return rep


def _send_new(
    conn: Conn, account_id: str, broker: BrokerAdapter, o: dict[str, Any], now: datetime, rep: RunReport
) -> None:
    """A 7c order was written as `submitted` after its risk check; send it (a broker reject moves it to broker_rejected)."""
    try:
        bid = broker.submit(
            BrokerOrder(o["client_order_id"], o["security_id"], o["side"], float(o["qty"]), o["session_date"])
        )
    except BrokerRejected as e:
        conn.execute(
            "update trading.orders set status = 'broker_rejected', updated_at = %s where order_id = %s",
            (now, o["order_id"]),
        )
        audit(conn, account_id, SYSTEM, "order_broker_rejected", "order", o["order_id"], {"error": str(e)})
        rep.broker_rejected += 1
        return
    conn.execute(
        "update trading.orders set broker_order_id = %s, updated_at = %s where order_id = %s",
        (bid, now, o["order_id"]),
    )
    audit(conn, account_id, SYSTEM, "order_sent", "order", o["order_id"], {"broker_order_id": bid})
    rep.submitted += 1


def _mark(conn: Conn, account_id: str, d: date) -> float | None:
    r = conn.execute(
        "select detail from trading.audit_events where account_id = %s and action = 'equity_mark' and object_id = %s order by seq limit 1",
        (account_id, d.isoformat()),
    ).fetchone()
    return None if r is None else float(r["detail"]["equity"])
