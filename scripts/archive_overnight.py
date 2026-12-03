"""Archive one trade date of extended-hours market data to Parquet (D-58; 23/5, contract-1.5). No database.

Runs at 08:00 ET for the previous trade date: the previous calendar day 21:00 ET -> the trade date's 20:00 ET, i.e.
overnight + transition + pre-market + regular + post-market (+ break). Symbols: config/session_23x5.yaml `archive`
(NVDA, AMD, AVGO, MU, TSM, MRVL, SMH, QQQ, SPY) plus the semis_peer_v1 basket constituents.

Contents: 1-minute bars for the whole window and, where the source provides them, NBBO quotes for the segments in
`archive.quote_segments`. Each row carries session_tag, trade_date and venue_scope; files are split by session_tag:

    data/archive/overnight/<trade_date>/bars_1m.<session_tag>.parquet
    data/archive/overnight/<trade_date>/quotes.<session_tag>.parquet
    data/archive/overnight/<trade_date>/manifest.json      (rows, sha256, per-symbol counts, warnings)

Rules
- Point in time: nothing inside the provider's delay is ever requested; a trade date whose window has not ended
  `delay_min` before now is refused (LookaheadError), and rows stamped after the request end are an error.
- Written once: an existing manifest means done (use --force to rewrite into a fresh folder swap).
- Keys only from the environment or the repo's .env / .env.local (ALPACA_PAPER_KEY_ID / ALPACA_PAPER_SECRET_KEY); never logged.
- `--provider fixture` writes SYNTHETIC data (虚构) for tests and dry runs.

Usage:
    uv run python scripts/archive_overnight.py                 # previous trade date
    uv run python scripts/archive_overnight.py --date 2026-12-07 [--provider fixture] [--root DIR] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import urllib.parse
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from sr.calendar import get_calendar
from sr.calendar.segments import regime_at, segments, trade_date_of, trade_date_window
from sr.config import load, repo_root
from sr.timeguard import LookaheadError, ensure_utc

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
QUOTES_URL = "https://data.alpaca.markets/v2/stocks/quotes"
KEY_ENV, SECRET_ENV = "ALPACA_PAPER_KEY_ID", "ALPACA_PAPER_SECRET_KEY"
BAR_COLS = ["symbol", "ts", "open", "high", "low", "close", "volume", "trade_count", "vwap"]
QUOTE_COLS = [
    "symbol",
    "ts",
    "bid",
    "ask",
    "bid_size",
    "ask_size",
    "bid_exchange",
    "ask_exchange",
    "conditions",
    "tape",
]


def cfg() -> dict[str, Any]:
    return dict(load("session_23x5")["archive"])


def symbols() -> list[str]:
    c = cfg()
    out = [str(s) for s in c["symbols"]]
    if c.get("include_basket"):
        out += [str(s) for s in load("benchmarks")[c["include_basket"]]["constituents"]]
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------------------------------------ providers
class Provider(Protocol):
    name: str
    venue_scope: str

    def bars_1m(self, syms: Sequence[str], start: datetime, end: datetime) -> pd.DataFrame: ...

    def quotes(self, sym: str, start: datetime, end: datetime, max_pages: int) -> tuple[pd.DataFrame, bool]:
        """(quotes, truncated)"""
        ...


def _env(name: str) -> str | None:
    v = os.environ.get(name)
    if v:
        return v
    for f in (repo_root() / ".env", repo_root() / ".env.local"):
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            k, sep, val = line.removeprefix("export ").partition("=")
            if sep and k.strip() == name and val.strip():
                return val.strip().strip('"').strip("'")
    return None


class AlpacaProvider:
    name = "alpaca"

    def __init__(self, http: Callable[[str], dict[str, Any]] | None = None, feed: str | None = None) -> None:
        self.feed = feed or str(cfg()["alpaca_feed"])
        self.venue_scope = (
            "sip_nms" if self.feed == "sip" else "ats_overnight" if self.feed == "boats" else self.feed
        )
        if http is None:
            from sr.marketdata.providers.alpaca import urllib_get

            key, secret = _env(KEY_ENV), _env(SECRET_ENV)
            if not key or not secret:
                raise SystemExit(
                    f"{KEY_ENV} / {SECRET_ENV} are not set (environment, .env or .env.local); nothing fetched"
                )
            http = urllib_get(key, secret)
        self.http = http

    @staticmethod
    def _iso(t: datetime) -> str:
        return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _pages(
        self, url: str, params: dict[str, Any], key: str, max_pages: int
    ) -> tuple[list[dict[str, Any]], bool]:
        rows: list[dict[str, Any]] = []
        token, n = None, 0
        while True:
            p = dict(params, **({"page_token": token} if token else {}))
            j = self.http(url + "?" + urllib.parse.urlencode(p))
            got = j.get(key) or {}
            if isinstance(got, dict):
                for sym, items in got.items():
                    rows += [{"symbol": sym, **x} for x in items or []]
            else:  # single-symbol endpoints return a list
                rows += [{"symbol": params.get("symbols"), **x} for x in got]
            token, n = j.get("next_page_token"), n + 1
            if not token:
                return rows, False
            if n >= max_pages:
                return rows, True

    def bars_1m(self, syms: Sequence[str], start: datetime, end: datetime) -> pd.DataFrame:
        p = {"symbols": ",".join(syms), "timeframe": "1Min", "start": self._iso(start), "end": self._iso(end),
             "adjustment": "raw", "feed": self.feed, "limit": 10000, "sort": "asc"}  # fmt: skip
        rows, _ = self._pages(BARS_URL, p, "bars", 10_000)
        f = pd.DataFrame(rows).rename(
            columns={
                "t": "ts",
                "o": "open",
                "h": "high",
                "l": "low",
                "c": "close",
                "v": "volume",
                "n": "trade_count",
                "vw": "vwap",
            }
        )
        return _frame(f, BAR_COLS)

    def quotes(self, sym: str, start: datetime, end: datetime, max_pages: int) -> tuple[pd.DataFrame, bool]:
        p = {"symbols": sym, "start": self._iso(start), "end": self._iso(end), "feed": self.feed, "limit": 10000,
             "sort": "asc"}  # fmt: skip
        rows, truncated = self._pages(QUOTES_URL, p, "quotes", max_pages)
        f = pd.DataFrame(rows).rename(
            columns={
                "t": "ts",
                "bp": "bid",
                "ap": "ask",
                "bs": "bid_size",
                "as": "ask_size",
                "bx": "bid_exchange",
                "ax": "ask_exchange",
                "c": "conditions",
                "z": "tape",
            }  # fmt: skip
        )
        return _frame(f, QUOTE_COLS), truncated


class FixtureProvider:
    """SYNTHETIC (虚构) minute bars and 30-second quotes; overnight rows only under the 23/5 regime."""

    name = "fixture"
    venue_scope = "sip_nms"

    def _grid(self, start: datetime, end: datetime, step_s: int) -> list[datetime]:
        cal = get_calendar()
        out, t = [], start
        cache: dict[date, list[Any]] = {}
        while t < end:
            d = trade_date_of(t, cal)
            segs = cache.setdefault(d, segments(d, cal))
            if any(s.start <= t < s.end and s.tag not in ("break", "transition") for s in segs):
                out.append(t)
            t += timedelta(seconds=step_s)
        return out

    def bars_1m(self, syms: Sequence[str], start: datetime, end: datetime) -> pd.DataFrame:
        rows = []
        grid = self._grid(start, end, 60)
        for k, s in enumerate(syms):
            for i, t in enumerate(grid):
                px = 100 + 10 * k + math.sin(i / 37 + k)
                rows.append({"symbol": s, "ts": t, "open": px, "high": px + 0.05, "low": px - 0.05, "close": px,
                             "volume": 100 + i % 50, "trade_count": 3 + i % 7, "vwap": px})  # fmt: skip
        return _frame(pd.DataFrame(rows), BAR_COLS)

    def quotes(self, sym: str, start: datetime, end: datetime, max_pages: int) -> tuple[pd.DataFrame, bool]:
        rows = []
        for i, t in enumerate(self._grid(start, end, 30)):
            mid = 100 + math.sin(i / 23)
            rows.append({"symbol": sym, "ts": t, "bid": mid - 0.03, "ask": mid + 0.03, "bid_size": 2, "ask_size": 3,
                         "bid_exchange": "Q", "ask_exchange": "P", "conditions": ["R"], "tape": "C"})  # fmt: skip
        return _frame(pd.DataFrame(rows), QUOTE_COLS), False


def _frame(f: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    for c in cols:
        if c not in f.columns:
            f[c] = None
    f = f[cols].copy()
    f["ts"] = pd.to_datetime(f["ts"], utc=True)
    if "conditions" in f.columns:
        f["conditions"] = f["conditions"].map(lambda v: ",".join(v) if isinstance(v, list) else v)
    return f


# ------------------------------------------------------------------------------------------------ archive
def previous_trade_date(now: datetime) -> date:
    """Newest trade date whose window ended at least `delay_min` before `now`."""
    cal = get_calendar()
    t = ensure_utc(now, "now").to_pydatetime() - timedelta(minutes=int(cfg()["delay_min"]))
    d = t.astimezone(UTC).date() + timedelta(days=1)
    for _ in range(15):
        if cal.session(d).is_open and trade_date_window(d, cal)[1] <= t:
            return d
        d -= timedelta(days=1)
    raise RuntimeError(f"no complete trade date found before {now.isoformat()}")


def tag(frame: pd.DataFrame, trade_date: date, venue_scope: str) -> pd.DataFrame:
    """session_tag / trade_date / venue_scope per row; rows outside every segment are `closed`."""
    f = frame.copy()
    f["session_tag"] = "closed"
    for s in segments(trade_date):
        m = (f["ts"] >= pd.Timestamp(s.start)) & (f["ts"] < pd.Timestamp(s.end))
        f.loc[m, "session_tag"] = s.tag
    f["trade_date"] = trade_date
    f["venue_scope"] = venue_scope
    return f


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def archive(
    trade_date: date, provider: Provider, root: Path, now: datetime, force: bool = False
) -> dict[str, Any]:
    now = ensure_utc(now, "now").to_pydatetime()
    c = cfg()
    start, end = trade_date_window(trade_date)
    readable_until = now - timedelta(minutes=int(c["delay_min"]))
    if end > readable_until:
        raise LookaheadError(
            f"trade date {trade_date} ends {end.isoformat()}; data is readable only up to {readable_until.isoformat()}"
        )
    out = root / trade_date.isoformat()
    if (out / "manifest.json").exists() and not force:
        return dict(json.loads((out / "manifest.json").read_text()), skipped=True)
    syms = symbols()
    warnings: list[str] = []

    def check(f: pd.DataFrame, what: str) -> pd.DataFrame:
        late = f[f["ts"] > pd.Timestamp(readable_until)]
        if len(late):
            raise LookaheadError(f"{what}: {len(late)} rows stamped after {readable_until.isoformat()}")
        return f[(f["ts"] >= pd.Timestamp(start)) & (f["ts"] < pd.Timestamp(end))]

    bars = tag(check(provider.bars_1m(syms, start, end), "bars_1m"), trade_date, provider.venue_scope)
    quotes, truncated = [], []
    for s in segments(trade_date):
        if s.tag not in c["quote_segments"]:
            continue
        for sym in syms:
            q, cut = provider.quotes(sym, s.start, s.end, int(c["max_quote_pages"]))
            if cut:
                truncated.append(f"{sym}:{s.tag}")
            quotes.append(check(q, f"quotes {sym}"))
    qf = tag(pd.concat(quotes, ignore_index=True), trade_date, provider.venue_scope) if quotes else None
    if truncated:
        warnings.append(f"quote pages capped (max_quote_pages) for {', '.join(truncated)}")
    regime = regime_at(start + timedelta(hours=1))
    if regime == "nms_23x5" and not (bars["session_tag"] == "overnight").any():
        warnings.append(
            "no overnight bars from the provider although the 23/5 regime is active (check SIP coverage)"
        )

    tmp = root / f".{trade_date.isoformat()}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    files: dict[str, Any] = {}
    for kind, f in (("bars_1m", bars), ("quotes", qf)):
        if f is None:
            continue
        for st, part in f.groupby("session_tag", sort=False):
            name = f"{kind}.{st}.parquet"
            part.sort_values(["symbol", "ts"]).to_parquet(tmp / name, index=False)
            files[name] = {
                "rows": int(len(part)),
                "sha256": _sha(tmp / name),
                "rows_by_symbol": {
                    str(k): int(v) for k, v in part["symbol"].value_counts().sort_index().items()
                },
            }
    manifest = {
        "trade_date": trade_date.isoformat(),
        "window_utc": [start.isoformat(), end.isoformat()],
        "regime": regime,
        "provider": provider.name,
        "venue_scope": provider.venue_scope,
        "synthetic": provider.name == "fixture",
        "symbols": syms,
        "quote_segments": list(c["quote_segments"]),
        "fetched_at": now.isoformat(),
        "readable_until": readable_until.isoformat(),
        "session_model_version": load("session_23x5")["session_model_version"],
        "files": files,
        "warnings": warnings,
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", type=date.fromisoformat, help="trade date (default: the previous complete one)")
    ap.add_argument("--provider", choices=["alpaca", "fixture"], default=None)
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--force", action="store_true", help="rewrite an existing trade date")
    a = ap.parse_args(argv)
    now = datetime.now(UTC)
    name = a.provider or str(cfg()["provider"])
    provider: Provider = FixtureProvider() if name == "fixture" else AlpacaProvider()
    root = a.root or repo_root() / str(cfg()["root"])
    d = a.date or previous_trade_date(now)
    m = archive(d, provider, root, now, force=a.force)
    status = "already archived" if m.get("skipped") else "archived"
    total = {k: v["rows"] for k, v in m["files"].items()}
    print(f"{d} {status} ({m['provider']}, {m['venue_scope']}, regime {m['regime']}): {json.dumps(total)}")
    for w in m["warnings"]:
        print(f"WARNING: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
