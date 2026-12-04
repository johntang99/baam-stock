"""Mid-horizon settlement on official closes (DP 5.08; AC-62, AC-63; OQ-75).

The window is fixed by the forecast itself: start = first official close after `published_at`, end = the k-th
official close after it (= `target_end_at`). Prices are the daily bars AVAILABLE by the settlement run (a bar
published later raises in load_bars; a bar not there yet -> not_due). Returns come from the total-return index, so a
split or dividend inside the window is applied, never read as a price jump; the raw closes are kept as
`official_close` reference quotes (start / end, security and basket). The outcome uses the LOCKED threshold.
Missing security bar -> unsettleable/no_sync_end_quote (no start or end price); missing basket bar ->
unsettleable/benchmark_unavailable. Append-only through sr.settle.settle.append_settlement.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from sr.config import load
from sr.db import Conn
from sr.eval.metrics import brier
from sr.horizon import labels as lb
from sr.horizon.bars import load_bars, with_index
from sr.labels.thresholds import classify
from sr.settle.settle import SettleResult, append_settlement, weights_for
from sr.timeguard import ensure_utc

HORIZON_ROWS = {t["target_row_id"]: t["target_id"] for t in load("horizon")["targets"]}


def _close_quote(conn: Conn, bar: dict[str, Any], source_id: str) -> str:
    qid = f"rq_{bar['security_id'].removeprefix('sec_')}_{bar['session_date'].strftime('%Y%m%d')}_oc"
    conn.execute(
        """insert into reference_quotes (quote_id, security_id, quote_ts, received_at, session_type, last, price_type,
               is_qualifying, quote_rule_version, vendor_source_id, adjustment_basis)
           values (%s, %s, %s, %s, 'regular', %s, 'official_close', true, %s, %s, 'raw_official_close')
           on conflict do nothing""",
        (qid, bar["security_id"], bar["official_close_ts"], bar["received_at"], float(bar["close"]),
         load("quote_rules")["quote_rule_version"], source_id),
    )  # fmt: skip
    return qid


def settle(
    conn: Conn, prediction_id: str, as_of: datetime, source_id: str = "src_fixture_synthetic"
) -> SettleResult:
    p = conn.execute("select * from predictions where prediction_id = %s", (prediction_id,)).fetchone()
    if p is None:
        raise KeyError(prediction_id)
    if p["target_row_id"] not in HORIZON_ROWS:
        raise ValueError(f"{prediction_id} is not a mid-horizon forecast")
    if p["status"] in ("abstained", "pending_evaluation"):
        return SettleResult("not_settleable", detail=str(p["status"]))
    t = ensure_utc(as_of, "as_of")
    k = lb.sessions_of(HORIZON_ROWS[p["target_row_id"]])
    win = lb.window_for(p["published_at"], k)
    if win.end_at > t.to_pydatetime():
        return SettleResult("not_due", detail="window not over")
    w = weights_for(conn, p["locked"]["benchmark_version_id"])
    sec = p["security_id"]
    bars = load_bars(conn, [sec, *w], win.start.session_date, win.end.session_date, t.to_pydatetime())
    have = {(b["security_id"], b["session_date"]) for b in bars.to_dict("records")}
    missing = [
        x for x in (sec, *w) for dd in (win.start.session_date, win.end.session_date) if (x, dd) not in have
    ]
    grace = pd.Timedelta(hours=float(load("horizon")["window"]["settle_grace_hours"]))
    if missing and t < pd.Timestamp(win.end_at) + grace:
        return SettleResult("not_due", detail=f"waiting for {len(missing)} daily bar(s)")
    fields: dict[str, Any] = {
        "start_quote_id": None, "end_quote_id": None, "benchmark_start_quote_ids": [], "benchmark_end_quote_ids": [],
        "stock_return_pct": None, "benchmark_return_pct": None, "relative_return_pp": None, "outcome_class": None,
        "hit": None, "brier": None, "abs_relative_move_pp": None, "pinball_loss": None, "quantile_hits": None,
        "invalid_reason": None,
    }  # fmt: skip
    ends = [(sec, win.start.session_date), (sec, win.end.session_date)]
    if any(e not in have for e in ends):
        fields["invalid_reason"] = "no_sync_end_quote"
        return append_settlement(conn, prediction_id, fields, t.to_pydatetime(),
                                 "Could not settle: an official close is missing at the window start or end.", "unsettleable")  # fmt: skip
    if any((c, dd) not in have for c in w for dd in (win.start.session_date, win.end.session_date)):
        fields["invalid_reason"] = "benchmark_unavailable"
        return append_settlement(conn, prediction_id, fields, t.to_pydatetime(),
                                 "Could not settle: a peer-basket member is missing an official close.", "unsettleable")  # fmt: skip
    idx = with_index(bars).pivot(index="session_date", columns="security_id", values="tr_index").sort_index()
    r = lb.relative_pp(idx, sec, w, win.start.session_date, win.end.session_date)
    assert r is not None
    stock, basket, rel = r
    recs: dict[tuple[str, Any], dict[str, Any]] = {
        (str(b["security_id"]), b["session_date"]): {str(k): v for k, v in b.items()}
        for b in bars.to_dict("records")
    }
    fields |= {
        "start_quote_id": _close_quote(conn, recs[(sec, win.start.session_date)], source_id),
        "end_quote_id": _close_quote(conn, recs[(sec, win.end.session_date)], source_id),
        "benchmark_start_quote_ids": [_close_quote(conn, recs[(c, win.start.session_date)], source_id) for c in sorted(w)],
        "benchmark_end_quote_ids": [_close_quote(conn, recs[(c, win.end.session_date)], source_id) for c in sorted(w)],
        "stock_return_pct": round(stock, 9), "benchmark_return_pct": round(basket, 9), "relative_return_pp": round(rel, 9),
        "abs_relative_move_pp": round(abs(rel), 9),
    }  # fmt: skip
    splits = bars[(bars["security_id"] == sec) & (bars["split_ratio"] != 1)]
    note = (
        f" The window includes a corporate action (split {', '.join(str(x) for x in splits['session_date'])}); computed on the total-return index."
        if len(splits)
        else ""
    )
    if p["probabilities"] and p["threshold_pp"] is not None:
        cls = classify(rel, float(p["threshold_pp"]))
        fields |= {
            "outcome_class": cls,
            "hit": cls == p["predicted_class"],
            "brier": round(brier(p["probabilities"], cls), 9),
        }
    text = (f"{win.start.session_date} close → {win.end.session_date} close: stock {stock:+.2f}%, basket {basket:+.2f}%, "
            f"relative {rel:+.2f}pp (threshold ±{float(p['threshold_pp'] or 0):.2f}pp)." + note)  # fmt: skip
    return append_settlement(conn, prediction_id, fields, t.to_pydatetime(), text, "settled")
