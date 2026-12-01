"""Databento market data (D-13; OQ-78; config/marketdata.yaml md-0.1).

Three parts:
- **Fetch** (`estimate` / `fetch`): historical requests are priced with the free `metadata.get_cost` first; `fetch`
  refuses above `max_usd` and without an explicit `yes`. Nothing in the pipeline calls it on its own.
- **Cache** (`build_cache`): downloaded DBN files → the 1-second quote layer (`cache/quotes_1s/<date>.parquet`, the
  same columns as the fixture), the 1-minute quote layer for long history (`cache/quotes_1m/<date>.parquet` from
  bbo-1m / cbbo-1m, split-adjusted; OQ-84), official open / close crosses (`cache/closes.parquet`) and consolidated daily bars
  (`cache/daily_ohlcv.parquet`). REAL vendor data: internal use only, kept in the git-ignored data directory.
- **Read** (`DatabentoProvider`, `DatabentoDailyBars`): the `MarketDataProvider` / `DailyBarSource` interfaces over
  the cache, with the as_of guard (a read past as_of raises). `stream_quotes` is the live feed; it is OFF unless
  `databento.live.enabled` is true (needs the live licence) — a person turns it on.

The transforms take the frames `DBNStore.to_df().reset_index()` returns, so tests use small hand-made frames.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from sr.calendar import get_calendar
from sr.config import load, repo_root
from sr.marketdata.providers.base import OfficialClose, QuoteTick
from sr.timeguard import LookaheadError, ensure_utc

SOURCE_ID = "src_databento"
LAYER_COLS = [
    "ts",
    "symbol",
    "security_id",
    "quote_ts",
    "received_at",
    "bid",
    "ask",
    "last",
    "halted",
    "luld_pause",
]
LULD_REASONS = {
    50,
    51,
}  # Databento StatusReason for LULD / volatility pauses (best effort; halts use is_trading)
UNDEF_PRICE = 2**63 - 1  # Databento's "no price" sentinel (fixed-point int)


def cfg() -> dict[str, Any]:
    return dict(load("marketdata")["databento"])


def sid_of(symbol: str) -> str:
    return f"sec_{symbol.lower()}"


def cache_dir() -> Path:
    p = Path(cfg()["cache_dir"])
    return p if p.is_absolute() else repo_root() / p


def api_key() -> str:
    """DATABENTO_API_KEY from the environment, else .env.local / .env at the repo root. Never logged."""
    key = os.environ.get("DATABENTO_API_KEY", "")
    for f in (repo_root() / ".env.local", repo_root() / ".env"):
        if key or not f.exists():
            continue
        for line in f.read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip().removeprefix("export ").strip() == "DATABENTO_API_KEY":
                key = v.strip().strip('"').strip("'")
    if not key.startswith("db-"):
        raise RuntimeError("DATABENTO_API_KEY missing (set it in .env.local; never commit it)")
    return key


# ------------------------------------------------------------------------------------------------ fetch
@dataclass(frozen=True)
class Request:
    name: str
    dataset: str
    schema: str
    symbols: tuple[str, ...]
    start: str
    end: str  # exclusive

    def __post_init__(self) -> None:
        # a paid request with a mangled symbol list (a comma string split into letters) wastes credits;
        # the universe has no one-letter tickers, so one-letter symbols are refused
        if isinstance(self.symbols, str) or any(len(s) < 2 or "," in s for s in self.symbols):
            raise ValueError(f"{self.name}: symbols must be a tuple of tickers, got {self.symbols!r:.80}")

    def kwargs(self) -> dict[str, Any]:
        return {"dataset": self.dataset, "schema": self.schema, "symbols": list(self.symbols),
                "start": self.start, "end": self.end}  # fmt: skip


def plan(kind: str, symbols: Sequence[str], start: date, end: date) -> list[Request]:
    """Requests for one kind of data over [start, end] (end inclusive). kinds: quotes, status, closes, daily."""
    c, e, s = cfg(), (end + timedelta(days=1)).isoformat(), start.isoformat()
    tag = f"{start:%Y%m%d}_{end:%Y%m%d}"
    syms = tuple(symbols)
    if kind == "quotes":
        return [Request(f"quotes_{tag}", c["quotes"]["dataset"], c["quotes"]["schema"], syms, s, e)]
    if kind == "status":
        return [Request(f"status_{tag}", c["status"]["dataset"], c["status"]["schema"], syms, s, e)]
    if kind == "daily":
        d = c["daily_ohlcv"]
        return [Request(f"daily_{tag}", d["dataset"], d["schema"], syms, s, e)]
    if kind == "closes":
        by: dict[str, list[str]] = {}
        for sym in syms:
            by.setdefault(c["closes"]["by_symbol"].get(sym, c["closes"]["default"]), []).append(sym)
        return [Request(f"closes_{ds.split('.')[0].lower()}_{tag}", ds, "statistics", tuple(v), s, e) for ds, v in by.items()]  # fmt: skip
    raise ValueError(f"unknown kind {kind!r} (quotes, status, closes, daily)")


def estimate(client: Any, requests: Sequence[Request]) -> list[dict[str, Any]]:
    """Free: Databento's get_cost / get_billable_size for each request."""
    return [{"name": r.name, "dataset": r.dataset, "schema": r.schema, "start": r.start, "end": r.end,
             "usd": float(client.metadata.get_cost(**r.kwargs())),
             "bytes": int(client.metadata.get_billable_size(**r.kwargs()))} for r in requests]  # fmt: skip


def fetch(
    client: Any, requests: Sequence[Request], max_usd: float, yes: bool, out: Path | None = None
) -> dict[str, Any]:
    """Spends credits. Re-estimates first; refuses above max_usd or without yes. Appends to raw/manifest.jsonl."""
    est = estimate(client, requests)
    total = sum(e["usd"] for e in est)
    result: dict[str, Any] = {
        "estimate_usd": round(total, 4),
        "max_usd": max_usd,
        "requests": est,
        "files": [],
    }
    if total > max_usd:
        result["refused"] = f"estimate ${total:.2f} is above the approved cap ${max_usd:.2f}"
        return result
    if not yes:
        result["refused"] = "estimate only: pass --yes after a person approves this cost"
        return result
    raw = (out or cache_dir()) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for r, e in zip(requests, est, strict=True):
        path = raw / f"{r.name}.dbn.zst"
        client.timeseries.get_range(**r.kwargs(), stype_in="raw_symbol", path=str(path))
        rec = {
            **e,
            "symbols": list(r.symbols),
            "file": path.name,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        with (raw / "manifest.jsonl").open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        result["files"].append(path.name)
    return result


# ------------------------------------------------------------------------------------------------ transforms
def halts_from_status(st: pd.DataFrame) -> dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]]:
    """Halt / LULD intervals [from, to) per symbol from `status` records (is_trading N → Y)."""
    out: dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]] = {}
    if st.empty:
        return out
    for sym, g in st.sort_values("ts_recv").groupby("symbol"):
        start: pd.Timestamp | None = None
        luld = False
        for r in g.itertuples(index=False):
            ts = pd.Timestamp(str(r.ts_recv))
            trading = str(getattr(r, "is_trading", "~"))
            if trading == "N" and start is None:
                start, luld = ts, int(getattr(r, "reason", 0)) in LULD_REASONS
            elif trading == "Y" and start is not None:
                out.setdefault(str(sym), []).append((start, ts, luld))
                start = None
        if start is not None:  # still halted at the end of the file
            out.setdefault(str(sym), []).append((start, pd.Timestamp.max.tz_localize("UTC"), luld))
    return out


def layer_from_bbo(raw: pd.DataFrame, halts: dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]] | None = None,
                   freq: str = "1s") -> pd.DataFrame:  # fmt: skip
    """Regular-session layer: at each grid time S (every second, or every minute with freq="1min") the last record
    RECEIVED at or before S (never after). 1-second: quote_ts = the record's ts_event, received_at = its ts_recv.
    1-minute (bbo-1m / cbbo-1m): the record is the book AT its interval end (ts_recv) and ts_event is the last TRADE
    time, so quote_ts = received_at = ts_recv; a minute with no record of its own shows the older one as stale."""
    minute = freq != "1s"
    raw = raw.dropna(subset=["bid_px_00", "ask_px_00"])
    raw = raw[(raw["bid_px_00"] > 0) & (raw["ask_px_00"] > 0)]
    if raw.empty:
        return pd.DataFrame(columns=LAYER_COLS)
    cal = get_calendar()
    grid_parts = []
    for d in sorted(raw["ts_recv"].dt.tz_convert("America/New_York").dt.date.unique()):
        s = cal.session(d)
        if s.is_open and s.open_at is not None and s.close_at is not None:
            grid_parts.append(pd.date_range(s.open_at, s.close_at, freq=freq, tz="UTC"))
    if not grid_parts:
        return pd.DataFrame(columns=LAYER_COLS)
    grid = pd.DatetimeIndex(pd.concat([pd.Series(g) for g in grid_parts])).as_unit("ns")
    out = []
    for sym, g in raw.groupby("symbol"):
        g = g.sort_values("ts_recv").assign(ts=lambda x: x["ts_recv"].dt.as_unit("ns"))
        m = pd.merge_asof(pd.DataFrame({"ts": grid}), g, on="ts", direction="backward").dropna(
            subset=["bid_px_00"]
        )
        halted = pd.Series(False, index=m.index)
        luld = pd.Series(False, index=m.index)
        for a, b, is_luld in (halts or {}).get(str(sym), []):
            w = (m["ts"] >= a) & (m["ts"] < b)
            (luld if is_luld else halted).loc[w] = True
        out.append(pd.DataFrame({
            "ts": m["ts"], "symbol": str(sym), "security_id": sid_of(str(sym)),
            "quote_ts": m["ts_recv"] if minute else m["ts_event"], "received_at": m["ts_recv"],
            "bid": m["bid_px_00"].astype(float), "ask": m["ask_px_00"].astype(float),
            "last": m["price"].astype(float).fillna((m["bid_px_00"] + m["ask_px_00"]) / 2),
            "halted": halted.to_numpy(), "luld_pause": luld.to_numpy(),
        }))  # fmt: skip
    f = pd.concat(out, ignore_index=True).sort_values(["ts", "symbol"]).reset_index(drop=True)
    for c in ("ts", "quote_ts", "received_at"):
        f[c] = pd.to_datetime(f[c], utc=True).dt.as_unit("us")
    return f


def split_factors(splits: Sequence[dict[str, Any]] | None = None) -> dict[str, list[tuple[date, float]]]:
    """{symbol: [(ex_date, ratio), …]} from config `databento.splits`."""
    out: dict[str, list[tuple[date, float]]] = {}
    for x in cfg()["splits"] if splits is None else splits:
        out.setdefault(str(x["symbol"]), []).append((pd.Timestamp(x["ex_date"]).date(), float(x["ratio"])))
    return out


def split_adjust(
    layer: pd.DataFrame, day: date, factors: dict[str, list[tuple[date, float]]]
) -> pd.DataFrame:
    """Back-adjust one session's prices to today's share count: divide by every later split's ratio, so overnight
    and multi-day features (gap, 390-minute volatility) do not see a split as a price jump. Spreads and returns
    inside the session are unchanged."""
    f = layer.copy()
    for sym, items in factors.items():
        k = 1.0
        for ex, ratio in items:
            if day < ex:
                k *= ratio
        if k != 1.0:
            w = f["symbol"] == sym
            for c in ("bid", "ask", "last"):
                f.loc[w, c] = f.loc[w, c] / k
    return f


def closes_from_statistics(stats: pd.DataFrame) -> pd.DataFrame:
    """Official opening / closing cross per (symbol, session): price, exchange time (ts_event) and receipt (ts_recv).
    A later record for the same session replaces an earlier one (the exchange's correction)."""
    types = cfg()["stat_types"]
    cols = ["symbol", "security_id", "session_date", "open", "close", "close_ts", "received_at"]
    if stats.empty:
        return pd.DataFrame(columns=cols)
    s = stats[stats["stat_type"].isin([types["open"], types["close"]])].copy()
    s["session_date"] = s["ts_event"].dt.tz_convert("America/New_York").dt.date
    s = s.sort_values("ts_recv").groupby(["symbol", "session_date", "stat_type"]).last().reset_index()
    cl = s[s["stat_type"] == types["close"]][["symbol", "session_date", "price", "ts_event", "ts_recv"]]
    cl = cl.rename(columns={"price": "close", "ts_event": "close_ts", "ts_recv": "received_at"})
    cl = cl[
        cl["close"].notna() & (cl["close"] > 0)
    ]  # no closing cross on this venue (e.g. before a listing move)
    op = s[s["stat_type"] == types["open"]][["symbol", "session_date", "price"]].rename(
        columns={"price": "open"}
    )
    f = cl.merge(op, on=["symbol", "session_date"], how="left")
    f["security_id"] = f["symbol"].map(sid_of)
    out: pd.DataFrame = f[cols].sort_values(["symbol", "session_date"]).reset_index(drop=True)
    return out


def split_candidates(closes: pd.DataFrame) -> list[dict[str, Any]]:
    """Every close-to-close jump of at least min_ratio either way (prev / close for a split, close / prev for a
    reverse split). `whole` says whether it sits within tolerance of a whole ratio; either way it is a candidate,
    so an unexplained jump can never pass as an ordinary day."""
    d = cfg()["split_detection"]
    lo, tol = float(d["min_ratio"]), float(d["tolerance_pct"]) / 100
    out = []
    for sym, g in closes.sort_values("session_date").groupby("symbol"):
        prev = g["close"].shift(1)
        for kind, r in (("split", prev / g["close"]), ("reverse_split", g["close"] / prev)):
            for i in g.index[r >= lo]:
                k = max(round(float(r[i])), 2)
                out.append({"symbol": str(sym), "ex_date": g.loc[i, "session_date"], "kind": kind,
                            "ratio": k if kind == "split" else 1 / k, "observed": round(float(r[i]), 4),
                            "whole": abs(float(r[i]) / k - 1) <= tol})  # fmt: skip
    return out


def daily_bars_frame(closes: pd.DataFrame, ohlcv: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict[str, list[dict[str, Any]]]]:  # fmt: skip
    """daily_bars rows from official closes (+ consolidated OHLCV where present) and the configured splits.
    Returns (frame, refused): a symbol with a split candidate missing from config is refused whole, never guessed."""
    from sr.horizon.bars import COLS

    known = {(str(x["symbol"]), pd.Timestamp(x["ex_date"]).date()): float(x["ratio"]) for x in cfg()["splits"]
             if x.get("status") in ("proposed", "confirmed")}  # fmt: skip
    refused: dict[str, list[dict[str, Any]]] = {}
    for c in split_candidates(closes):
        if (c["symbol"], c["ex_date"]) not in known:
            refused.setdefault(c["symbol"], []).append(c)
    lag = timedelta(minutes=int(load("horizon")["window"]["bars_available_after_close_min"]))
    f = closes[~closes["symbol"].isin(refused)].copy()
    if ohlcv is not None and not ohlcv.empty:
        o = ohlcv.assign(session_date=ohlcv["ts_event"].dt.tz_convert("UTC").dt.date)
        o = o[["symbol", "session_date", "high", "low", "volume"]]
        f = f.merge(o, on=["symbol", "session_date"], how="left")
    else:
        f["high"] = f["low"] = f["volume"] = None
    f["split_ratio"] = [known.get((s, d), 1.0) for s, d in zip(f["symbol"], f["session_date"], strict=True)]
    f["dividend_cash"] = 0.0
    f["official_close_ts"] = f["close_ts"]
    # Databento's receive clock can trail the exchange stamp by microseconds; never mark data available earlier
    # than the exchange says it happened (received_at = the later of the two).
    f["received_at"] = pd.concat([pd.to_datetime(f["received_at"], utc=True), pd.to_datetime(f["official_close_ts"], utc=True)], axis=1).max(axis=1)  # fmt: skip
    f["available_at"] = f["received_at"] + lag
    for col in (
        "open",
        "high",
        "low",
    ):  # missing → None (NULL), so a reload compares equal and stays one version
        f[col] = pd.Series([_num(x, float) for x in f[col].tolist()], index=f.index, dtype=object)
    f["volume"] = pd.Series([_num(x, int) for x in f["volume"].tolist()], index=f.index, dtype=object)
    return f[COLS].reset_index(drop=True), refused


def _num(x: Any, kind: type) -> Any:
    return None if x is None or pd.isna(x) else kind(x)


# ------------------------------------------------------------------------------------------------ cache
def _read_dbn(path: Path) -> pd.DataFrame:
    import databento as db

    df: pd.DataFrame = db.DBNStore.from_file(str(path)).to_df().reset_index()
    return df


def _raw_by_schema(raw: Path) -> dict[str, list[Path]]:
    by: dict[str, list[Path]] = {}
    man = raw / "manifest.jsonl"
    if man.exists():
        for line in man.read_text().splitlines():
            r = json.loads(line)
            by.setdefault(f"{r['dataset']}|{r['schema']}", []).append(raw / r["file"])
    legacy = raw / "manifest.json"  # the first sample (scripts/databento_sample.py)
    if legacy.exists():
        for r in json.loads(legacy.read_text())["files"]:
            by.setdefault(f"{r['dataset']}|{r['schema']}", []).append(raw / f"{r['name']}.dbn.zst")
    return {k: sorted(set(v)) for k, v in by.items()}


def _dbn_chunks(path: Path, rows: int = 2_000_000) -> Iterable[pd.DataFrame]:
    import databento as db

    for chunk in db.DBNStore.from_file(str(path)).to_df(count=rows):
        yield chunk.reset_index()


def _et_date(ts: pd.Series) -> pd.Series:
    out: pd.Series = ts.dt.tz_convert("America/New_York").dt.date
    return out


def build_quote_days(files: Sequence[Path], halts: dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]],
                     out_dir: Path, force: bool = False,
                     chunks: Callable[[Path], Iterable[pd.DataFrame]] = _dbn_chunks, freq: str = "1s",
                     factors: dict[str, list[tuple[date, float]]] | None = None) -> dict[str, int]:  # fmt: skip
    """Streams BBO files (in time order) and writes one layer file per session, <out_dir>/<date>.parquet, so a year
    never sits in memory. Sessions already built are skipped unless force. `factors`: split back-adjustment."""
    out_dir.mkdir(parents=True, exist_ok=True)
    done = {p.stem for p in out_dir.glob("*.parquet")}
    report = {"built": 0, "skipped": 0, "rows": 0}
    pending: dict[date, list[pd.DataFrame]] = {}

    def flush(day: date) -> None:
        parts = pending.pop(day)
        if not force and day.isoformat() in done:
            report["skipped"] += 1
            return
        raw = pd.concat(parts, ignore_index=True).drop_duplicates(subset=["ts_recv", "symbol"])
        layer = layer_from_bbo(raw, halts, freq)
        if layer.empty:  # not a session (weekend / holiday records)
            return
        if factors:
            layer = split_adjust(layer, day, factors)
        _write(layer, out_dir / f"{day.isoformat()}.parquet")
        done.add(day.isoformat())
        report["built"] += 1
        report["rows"] += len(layer)

    for f in files:
        for chunk in chunks(f):
            if chunk.empty:
                continue
            chunk = chunk.assign(_d=_et_date(chunk["ts_recv"]))
            for day, g in chunk.groupby("_d"):
                pending.setdefault(cast(date, day), []).append(g.drop(columns="_d"))
            newest = max(chunk["_d"])
            for day in sorted(d for d in pending if d < newest):
                flush(day)
    for day in sorted(pending):
        flush(day)
    return report


def build_cache(root: Path | None = None, force: bool = False) -> dict[str, Any]:
    """DBN files in raw/ → cache/quotes_1s/<date>.parquet (one per session), cache/quotes_1m/<date>.parquet,
    cache/closes.parquet, cache/daily_ohlcv.parquet."""
    c, base = cfg(), root or cache_dir()
    by = _raw_by_schema(base / "raw")
    out_dir = base / "cache"
    out_dir.mkdir(parents=True, exist_ok=True)

    def frames(key: str) -> pd.DataFrame:
        parts = [_read_dbn(p) for p in by.get(key, []) if p.exists()]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    report: dict[str, Any] = {}
    st = frames(f"{c['status']['dataset']}|{c['status']['schema']}")
    qfiles = [p for p in by.get(f"{c['quotes']['dataset']}|{c['quotes']['schema']}", []) if p.exists()]
    if qfiles:
        first = {p: _first_ts(p) for p in qfiles}
        qfiles.sort(key=lambda p: first[p])
        report["quotes_1s"] = build_quote_days(qfiles, halts_from_status(st), out_dir / "quotes_1s", force)
    mfiles = [
        p
        for k in c.get("minute_quotes", [])
        for p in by.get(f"{k['dataset']}|{k['schema']}", [])
        if p.exists()
    ]
    if mfiles:
        first = {p: _first_ts(p) for p in mfiles}
        mfiles.sort(key=lambda p: first[p])
        report["quotes_1m"] = build_quote_days(mfiles, halts_from_status(st), out_dir / "quotes_1m", force,
                                               freq="1min", factors=split_factors())  # fmt: skip
    stats = pd.concat(
        [frames(k) for k in by if k.endswith("|statistics")] or [pd.DataFrame()], ignore_index=True
    )
    if not stats.empty:
        cl = closes_from_statistics(stats)
        _write(cl, out_dir / "closes.parquet")
        report["closes"] = {
            "rows": len(cl),
            "from": str(cl["session_date"].min()),
            "to": str(cl["session_date"].max()),
        }
    d = frames(f"{c['daily_ohlcv']['dataset']}|{c['daily_ohlcv']['schema']}")
    if not d.empty:
        d = d.drop_duplicates(subset=["ts_event", "symbol"])
        _write(
            d[["ts_event", "symbol", "open", "high", "low", "close", "volume"]],
            out_dir / "daily_ohlcv.parquet",
        )
        report["daily_ohlcv"] = {"rows": len(d)}
    return report


def _first_ts(path: Path) -> pd.Timestamp:
    import databento as db

    return pd.Timestamp(db.DBNStore.from_file(str(path)).start)


def _write(df: pd.DataFrame, path: Path) -> None:
    t = pa.Table.from_pandas(df, preserve_index=False)
    meta = {
        b"synthetic": b"false",
        b"source": SOURCE_ID.encode(),
        b"note": b"REAL vendor data; internal use only",
    }
    pq.write_table(t.replace_schema_metadata({**(t.schema.metadata or {}), **meta}), path)


# ------------------------------------------------------------------------------------------------ read
_DAY_CACHE: dict[str, pd.DataFrame] = {}


class DatabentoProvider:
    """MarketDataProvider over the local Databento cache (and the live feed when enabled).
    layer="quotes_1m": the 1-minute history layer (training datasets only; `quotes_1s` then returns minute rows)."""

    source_id = SOURCE_ID

    def __init__(self, root: Path | None = None, as_of: datetime | None = None,
                 live_factory: Callable[[str], Any] | None = None, layer: str = "quotes_1s") -> None:  # fmt: skip
        if layer not in ("quotes_1s", "quotes_1m"):
            raise ValueError(f"unknown quote layer {layer!r}")
        base = (root or cache_dir()) / "cache"
        self.as_of = ensure_utc(as_of, "as_of") if as_of is not None else None
        self.layer = layer
        self.resolution = "1m" if layer == "quotes_1m" else "1s"
        self._qdir, cp = base / layer, base / "closes.parquet"
        self._closes = pd.read_parquet(cp) if cp.exists() else pd.DataFrame()
        self.synthetic = False
        self._live_factory = live_factory

    def _check(self, end_utc: datetime) -> None:
        if self.as_of is not None and ensure_utc(end_utc, "end_utc") > self.as_of:
            raise LookaheadError(f"requested data up to {end_utc} after provider as_of {self.as_of}")

    @property
    def sessions(self) -> list[date]:
        return sorted(date.fromisoformat(p.stem) for p in self._qdir.glob("*.parquet"))

    def _day(self, d: date) -> pd.DataFrame:
        """Session files are shared by every provider instance (replay makes one per time step); a few stay loaded."""
        p = self._qdir / f"{d.isoformat()}.parquet"
        key = str(p)
        if key not in _DAY_CACHE:
            if len(_DAY_CACHE) >= 6:
                _DAY_CACHE.pop(next(iter(_DAY_CACHE)))
            _DAY_CACHE[key] = pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=LAYER_COLS)
        return _DAY_CACHE[key]

    @property
    def symbols(self) -> list[str]:
        s = self.sessions
        return sorted(self._day(s[-1])["symbol"].unique().tolist()) if s else []

    @property
    def security_ids(self) -> set[str]:
        return {sid_of(x) for x in self.symbols}

    def _sid(self, symbol: str) -> str:
        return symbol if symbol.startswith("sec_") else sid_of(symbol)

    def quotes_1s(self, symbols: list[str], start_utc: datetime, end_utc: datetime) -> pd.DataFrame:
        self._check(end_utc)
        s, e = ensure_utc(start_utc, "start_utc"), ensure_utc(end_utc, "end_utc")
        sids = [self._sid(x) for x in symbols]
        days = pd.date_range(
            s.tz_convert("America/New_York").date(), e.tz_convert("America/New_York").date(), freq="D"
        )
        parts = [f for f in (self._day(x.date()) for x in days) if not f.empty]
        if not parts:
            return pd.DataFrame(columns=LAYER_COLS)
        d = pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0]
        return d[d["security_id"].isin(sids) & (d["ts"] >= s) & (d["ts"] <= e)].reset_index(drop=True)

    def get_bars(
        self, symbol: str, start_utc: datetime, end_utc: datetime, interval: Literal["1s", "1m"]
    ) -> pa.Table:
        q = self.quotes_1s([symbol], start_utc, end_utc)
        q = q.assign(mid=(q["bid"] + q["ask"]) / 2)
        if interval == "1s":
            return pa.Table.from_pandas(q, preserve_index=False)
        bars = q.set_index("ts")["mid"].resample("1min", label="left", closed="left").ohlc().dropna()
        bars.index.name = "bar_start"
        return pa.Table.from_pandas(bars.reset_index(), preserve_index=False)

    def get_official_close(self, symbol: str, session_date: date) -> OfficialClose | None:
        """The listing exchange's closing-cross price. Not visible before it was received (as_of guard)."""
        if self._closes.empty:
            return None
        sid = self._sid(symbol)
        r = self._closes[
            (self._closes["security_id"] == sid) & (self._closes["session_date"] == session_date)
        ]
        if r.empty:
            return None
        row = r.iloc[-1]
        self._check(pd.Timestamp(row["received_at"]).to_pydatetime(warn=False))
        return OfficialClose(sid, session_date, float(row["close"]), pd.Timestamp(row["close_ts"]).to_pydatetime(warn=False),
                             "databento_listing_exchange_close")  # fmt: skip

    async def stream_quotes(self, symbols: list[str]) -> AsyncIterator[QuoteTick]:
        """Live 1-second best bid/ask + status. OFF unless databento.live.enabled (a person turns it on)."""
        c = cfg()
        if not c["live"]["enabled"]:
            raise RuntimeError(
                "Databento live is off (config/marketdata.yaml databento.live.enabled; needs the live licence)"
            )
        if self._live_factory is None:
            import databento as db

            def factory(key: str) -> Any:
                return db.Live(key=key)

            self._live_factory = factory
        client = self._live_factory(api_key())
        client.subscribe(
            dataset=c["quotes"]["dataset"],
            schema=c["quotes"]["schema"],
            symbols=symbols,
            stype_in="raw_symbol",
        )
        client.subscribe(
            dataset=c["status"]["dataset"],
            schema=c["status"]["schema"],
            symbols=symbols,
            stype_in="raw_symbol",
        )
        state: dict[str, tuple[bool, bool]] = {}
        async for rec in client:
            tick = record_to_tick(rec, client.symbology_map, state, datetime.now(UTC))
            if tick is not None:
                yield tick


def _px(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, int):
        return None if v == UNDEF_PRICE else v / 1e9
    return float(v)


def _ns(v: Any) -> datetime:
    return pd.Timestamp(int(v), unit="ns", tz="UTC").to_pydatetime()


def record_to_tick(rec: Any, symbology: dict[int, str], state: dict[str, tuple[bool, bool]], received_at: datetime) -> QuoteTick | None:  # fmt: skip
    """A live record → QuoteTick. Status records only update the symbol's halt state; other non-quote records are
    ignored. received_at = local receipt time (vendor latency = received_at - quote_ts)."""
    sym = symbology.get(int(getattr(rec, "instrument_id", -1)))
    if sym is None:
        return None
    if hasattr(rec, "is_trading"):
        trading = str(rec.is_trading)
        if trading in ("N", "Y"):
            luld = int(getattr(rec, "reason", 0)) in LULD_REASONS
            state[sym] = (trading == "N" and not luld, trading == "N" and luld)
        return None
    levels = getattr(rec, "levels", None)
    if not levels:
        return None
    bid, ask = _px(levels[0].bid_px), _px(levels[0].ask_px)
    if bid is None or ask is None:
        return None
    halted, luld = state.get(sym, (False, False))
    return QuoteTick(sym, sid_of(sym), _ns(rec.ts_event), received_at, bid, ask, _px(getattr(rec, "price", None)),
                     halted, luld)  # fmt: skip


class DatabentoDailyBars:
    """DailyBarSource over the cache: official closes from 2018-05 (+ consolidated OHLCV from 2024-07)."""

    source_id = SOURCE_ID

    def __init__(self, root: Path | None = None) -> None:
        base = (root or cache_dir()) / "cache"
        cl = pd.read_parquet(base / "closes.parquet")
        op = base / "daily_ohlcv.parquet"
        self.frame, self.refused = daily_bars_frame(cl, pd.read_parquet(op) if op.exists() else None)
        cal = get_calendar()
        self.missing: dict[
            str, int
        ] = {}  # open sessions between a symbol's first and last close with no close
        for sym, g in cl.groupby("symbol"):
            want = {
                x.session_date for x in cal.open_sessions(g["session_date"].min(), g["session_date"].max())
            }
            if n := len(want - set(g["session_date"])):
                self.missing[str(sym)] = n

    def bars(self, security_ids: Sequence[str], start: date, end: date) -> pd.DataFrame:
        f = self.frame
        return f[
            f["security_id"].isin(security_ids) & (f["session_date"] >= start) & (f["session_date"] <= end)
        ].copy()


def provider(as_of: datetime | None = None, fixture: str | None = None, layer: str = "quotes_1s") -> Any:
    """MARKETDATA_PROVIDER = fixture (default; needs a fixture path) | databento."""
    name = os.environ.get("MARKETDATA_PROVIDER", "fixture")
    if name == "databento":
        return DatabentoProvider(as_of=as_of, layer=layer)
    if layer != "quotes_1s":
        raise ValueError(f"layer {layer!r} needs MARKETDATA_PROVIDER=databento")
    if name == "fixture":
        from sr.marketdata.providers.fixture import FixtureProvider

        if not fixture:
            raise ValueError("MARKETDATA_PROVIDER=fixture needs a fixture path")
        return FixtureProvider(fixture, as_of=as_of)
    raise ValueError(f"unknown MARKETDATA_PROVIDER {name!r} (fixture | databento)")


def symbols_of(items: Iterable[str]) -> list[str]:
    return [s.removeprefix("sec_").upper() for s in items]
