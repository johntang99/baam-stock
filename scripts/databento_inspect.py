"""Databento FREE inspection for the D-13 sample: datasets, schemas, date ranges and cost estimates.

Uses only Databento's free metadata endpoints (list_datasets / list_schemas / get_dataset_range / get_cost /
get_billable_size). It NEVER downloads market data and never spends credits.

  uv run python scripts/databento_inspect.py [--json out.json] [--days 2026-11-24,2026-11-25]

The key is read from DATABENTO_API_KEY (environment, then .env.local / .env); it is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PILOTS = ["NVDA", "AMD", "AVGO", "MU"]
PEERS = ["TSM", "MRVL", "INTC", "QCOM", "TXN", "ADI", "AMAT", "LRCX", "KLAC"]
ETFS = ["SOXX", "SMH", "QQQ", "SPY"]
ALL = PILOTS + PEERS + ETFS
EQUITY_HINTS = ("EQUS", "XNAS", "XNYS", "ARCX", "DBEQ", "BATS", "BATY", "EDGA", "EDGX", "IEXG", "XBOS", "XPSX", "XCIS", "MEMX", "EPRL", "XCHI", "XASE")  # fmt: skip


def api_key() -> str:
    key = os.environ.get("DATABENTO_API_KEY", "")
    for f in (ROOT / ".env.local", ROOT / ".env"):
        if key or not f.exists():
            continue
        for line in f.read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip().removeprefix("export ").strip() == "DATABENTO_API_KEY":
                key = v.strip().strip('"').strip("'")
    if not key.startswith("db-"):
        sys.exit("DATABENTO_API_KEY missing or not a db-… key (set it in .env.local; never commit it)")
    return key


def _try(fn: Any, *a: Any, **k: Any) -> Any:
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001 - report, keep inspecting
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--days", default="2026-11-24,2026-11-25", help="sample sessions for quote-level data")
    ap.add_argument("--minute-from", default="2026-10-27")
    ap.add_argument("--daily-from", default="2016-01-01")
    args = ap.parse_args()

    import databento as db

    client = db.Historical(api_key())
    md = client.metadata
    out: dict[str, Any] = {"note": "free metadata only; no data downloaded", "datasets": {}, "costs": []}

    all_ds = _try(md.list_datasets)
    out["all_datasets"] = all_ds
    eq = [d for d in all_ds if isinstance(all_ds, list) and d.split(".")[0] in EQUITY_HINTS] if isinstance(all_ds, list) else []  # fmt: skip
    for ds in eq:
        out["datasets"][ds] = {
            "schemas": _try(md.list_schemas, dataset=ds),
            "range": _try(md.get_dataset_range, dataset=ds),
        }

    days = args.days.split(",")
    q_start, q_end = days[0], _next_day(days[-1])
    plan = [  # (label, schema, start, end)
        ("quotes 1s (L1, sample days)", "bbo-1s", q_start, q_end),
        ("quotes every change (L1, sample days)", "mbp-1", q_start, q_end),
        ("trades + quotes at trade (sample days)", "tbbo", q_start, q_end),
        ("minute bars (1 month)", "ohlcv-1m", args.minute_from, q_end),
        ("daily bars (10y)", "ohlcv-1d", args.daily_from, q_end),
        ("halts / trading status (sample days)", "status", q_start, q_end),
        ("official open/close stats (1 month)", "statistics", args.minute_from, q_end),
        ("instrument definitions (sample days)", "definition", q_start, q_end),
    ]
    for ds, info in out["datasets"].items():
        schemas = info["schemas"] if isinstance(info["schemas"], list) else []
        rng = info["range"]
        ds_start = rng.get("start", "")[:10] if isinstance(rng, dict) else ""
        for label, schema, s, e in plan:
            if schema not in schemas:
                continue
            s2 = max(s, ds_start) if ds_start else s
            kw = {"dataset": ds, "symbols": ALL, "schema": schema, "start": s2, "end": e}
            cost = _try(md.get_cost, **kw)
            size = _try(md.get_billable_size, **kw)
            out["costs"].append({"dataset": ds, "what": label, "schema": schema, "start": s2, "end": e,
                                 "usd": cost, "bytes": size})  # fmt: skip

    _print(out)
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2, default=str))


def _next_day(d: str) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def _print(out: dict[str, Any]) -> None:
    print("Equity datasets visible to this key:")
    for ds, info in out["datasets"].items():
        rng = info["range"]
        r = (
            f"{rng.get('start', '?')[:10]} → {rng.get('end', '?')[:10]}"
            if isinstance(rng, dict) and "error" not in rng
            else rng
        )
        print(f"  {ds:14} {r}\n      schemas: {info['schemas']}")
    print(f"\nCost estimates for {len(ALL)} symbols ({', '.join(ALL)}):")
    for c in out["costs"]:
        usd = c["usd"] if not isinstance(c["usd"], dict) else c["usd"]["error"]
        size = f"{c['bytes'] / 1e6:,.1f} MB" if isinstance(c["bytes"], int) else c["bytes"]
        usd_s = f"${usd:,.2f}" if isinstance(usd, int | float) else usd
        print(f"  {c['dataset']:14} {c['what']:42} {c['start']} → {c['end']}  {usd_s:>10}  {size}")
    print("\nNo data was downloaded.")


if __name__ == "__main__":
    main()
