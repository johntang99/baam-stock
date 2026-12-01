"""Convert a Databento 1-second BBO file (bbo-1s / cbbo-1s, DBN) into the 1-second layer parquet that
FixtureProvider and scripts/validate_sample.py read. REAL vendor data (synthetic=false); stays in data/ (git-ignored).

Each regular-session second gets the last record received at or before it (as-of join, never after it):
quote_ts = the record's ts_event (time of the latest update), received_at = the record's ts_recv. Halts come from
an optional status file (DBN `status` schema): a symbol is halted / LULD-paused between status messages saying so.

  uv run python scripts/databento_to_fixture.py IN.dbn.zst OUT.parquet [--status STATUS.dbn.zst]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from sr.calendar import get_calendar

# Halts use the status record's is_trading flag (Y / N / ~ unknown).
LULD_REASONS = {
    50,
    51,
}  # StatusReason: 50/51 = LULD pause / volatility pause (best-effort; reported, not trusted)


def convert(src: Path, dst: Path, status: Path | None) -> pd.DataFrame:
    import databento as db

    raw = db.DBNStore.from_file(str(src)).to_df().reset_index()
    raw = raw.dropna(subset=["bid_px_00", "ask_px_00"])
    raw = raw[(raw["bid_px_00"] > 0) & (raw["ask_px_00"] > 0)]
    cal = get_calendar()
    days = sorted(raw["ts_recv"].dt.tz_convert("America/New_York").dt.date.unique())
    grids = []
    for d in days:
        s = cal.session(d)
        if s.is_open and s.open_at is not None and s.close_at is not None:
            grids.append(pd.date_range(s.open_at, s.close_at, freq="1s", tz="UTC"))
    grid = pd.DatetimeIndex(pd.concat([pd.Series(g) for g in grids])).as_unit("us")

    halts = _halts(status) if status else {}
    out = []
    for sym, g in raw.groupby("symbol"):
        g = g.sort_values("ts_recv")
        frame = pd.DataFrame({"ts": grid})
        m = pd.merge_asof(frame, g.assign(ts=g["ts_recv"].dt.as_unit("us")), on="ts", direction="backward")
        m = m.dropna(subset=["bid_px_00"])
        h = halts.get(str(sym), [])
        halted = pd.Series(False, index=m.index)
        luld = pd.Series(False, index=m.index)
        for a, b, is_luld in h:
            w = (m["ts"] >= a) & (m["ts"] < b)
            (luld if is_luld else halted).loc[w] = True
        out.append(pd.DataFrame({
            "ts": m["ts"], "symbol": str(sym), "security_id": f"sec_{str(sym).lower()}",
            "quote_ts": m["ts_event"].dt.as_unit("us"), "received_at": m["ts_recv"].dt.as_unit("us"),
            "bid": m["bid_px_00"].astype(float), "ask": m["ask_px_00"].astype(float),
            "last": m["price"].astype(float).fillna((m["bid_px_00"] + m["ask_px_00"]) / 2),
            "halted": halted.values, "luld_pause": luld.values,
        }))  # fmt: skip
    df = pd.concat(out, ignore_index=True).sort_values(["ts", "symbol"]).reset_index(drop=True)
    table = pa.Table.from_pandas(df, preserve_index=False)
    meta = {
        "synthetic": "false",
        "source": f"databento:{src.name}",
        "note": "REAL vendor sample (D-13); internal use only",
    }
    table = table.replace_schema_metadata(
        {**(table.schema.metadata or {}), **{k.encode(): v.encode() for k, v in meta.items()}}
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, dst)
    return df


def _halts(path: Path) -> dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]]:
    import databento as db

    st = db.DBNStore.from_file(str(path)).to_df().reset_index().sort_values("ts_recv")
    out: dict[str, list[tuple[pd.Timestamp, pd.Timestamp, bool]]] = {}
    for sym, g in st.groupby("symbol"):
        open_at: pd.Timestamp | None = None
        luld = False
        for r in g.itertuples(index=False):
            trading = str(getattr(r, "is_trading", "~"))
            ts = pd.Timestamp(str(r.ts_recv))
            if trading == "N" and open_at is None:
                open_at, luld = ts, int(getattr(r, "reason", 0)) in LULD_REASONS
            elif trading == "Y" and open_at is not None:
                out.setdefault(str(sym), []).append((open_at, ts, luld))
                open_at = None
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--status")
    a = ap.parse_args()
    df = convert(Path(a.src), Path(a.dst), Path(a.status) if a.status else None)
    print(
        f"{a.dst}: {len(df):,} rows, {df['symbol'].nunique()} symbols, halted seconds {int(df['halted'].sum())}"
    )


if __name__ == "__main__":
    main()
