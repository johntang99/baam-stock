"""Download the approved D-13 Databento sample (user approved ≈ $0.86 on 2026-11-30).

Re-estimates every request with the free get_cost first and refuses to download if the total is above --max-usd
(default $2). Files go to data/databento/raw/ (git-ignored) as DBN (.dbn.zst); a manifest records costs and sizes.

  uv run python scripts/databento_sample.py [--max-usd 2] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from databento_inspect import ALL, ROOT, api_key  # noqa: E402

NAS = [s for s in ALL if s not in ("TSM", "SPY")]
DAYS = ("2026-11-24", "2026-11-26")  # sessions 11-24 and 11-25 (end exclusive)
BUNDLE = [  # (name, dataset, schema, symbols, start, end)
    ("cbbo1s_xnasbasic", "XNAS.BASIC", "cbbo-1s", ALL, *DAYS),
    ("bbo1s_equsmini", "EQUS.MINI", "bbo-1s", ALL, *DAYS),
    ("ohlcv1m_equsmini", "EQUS.MINI", "ohlcv-1m", ALL, "2026-10-27", "2026-11-26"),
    ("stats_xnas", "XNAS.ITCH", "statistics", NAS, "2018-05-01", "2026-11-26"),
    ("stats_xnys", "XNYS.PILLAR", "statistics", ["TSM"], "2018-05-01", "2026-11-26"),
    ("stats_arcx", "ARCX.PILLAR", "statistics", ["SPY"], "2018-05-01", "2026-11-26"),
    ("ohlcv1d_equssummary", "EQUS.SUMMARY", "ohlcv-1d", ALL, "2024-07-01", "2026-11-26"),
    ("ohlcv1d_xnas", "XNAS.ITCH", "ohlcv-1d", NAS, "2018-05-01", "2026-11-26"),
    ("status_xnas", "XNAS.ITCH", "status", NAS, *DAYS),
    ("definition_xnas", "XNAS.ITCH", "definition", NAS, *DAYS),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-usd", type=float, default=2.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import databento as db

    client = db.Historical(api_key())
    est = []
    for name, ds, sch, syms, s, e in BUNDLE:
        kw: dict[str, Any] = {"dataset": ds, "schema": sch, "symbols": syms, "start": s, "end": e}
        est.append(
            (name, kw, float(client.metadata.get_cost(**kw)), int(client.metadata.get_billable_size(**kw)))
        )
    total = sum(c for _, _, c, _ in est)
    for name, kw, c, b in est:
        print(f"  {name:22} {kw['dataset']:13} {kw['schema']:11} ${c:6.2f}  {b / 1e6:8.1f} MB")
    print(f"Estimated total ${total:.2f} (cap ${args.max_usd:.2f})")
    if total > args.max_usd:
        sys.exit("Refusing: estimate above the approved cap")
    if args.dry_run:
        return

    out = ROOT / "data/databento/raw"
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "downloaded_at": datetime.now(UTC).isoformat(),
        "estimated_usd": round(total, 4),
        "files": [],
    }
    for name, kw, c, b in est:
        path = out / f"{name}.dbn.zst"
        client.timeseries.get_range(**kw, stype_in="raw_symbol", path=str(path))
        manifest["files"].append(
            {"name": name, **kw, "est_usd": c, "billable_bytes": b, "file_bytes": path.stat().st_size}
        )
        print(f"  saved {path.relative_to(ROOT)} ({path.stat().st_size / 1e6:.1f} MB)")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
