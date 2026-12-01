"""D-35 check on every cached Databento session (OQ-78/79): runs scripts/validate_sample.py's report per session file
in parallel and summarises (overall, per symbol, worst sessions). Reads data/databento/cache/quotes_1s/*.parquet.

  uv run python scripts/databento_validate_days.py [--step-s 300] [--workers 6] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]


def one(args: tuple[str, int]) -> dict[str, Any]:
    from validate_sample import report

    path, step = args
    r = report(path, None, step)
    return {"session": Path(path).stem, "overall": r["overall"],
            "per_symbol": {k: float(v["qualifying_quote_pct"]) for k, v in r["per_symbol"].items()},
            "sync": {k: v["sync_success_pct"] for k, v in r["sync"].items()}}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "data/databento/cache/quotes_1s"))
    ap.add_argument("--step-s", type=int, default=300)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    files = sorted(str(p) for p in Path(a.dir).glob("*.parquet"))
    with ProcessPoolExecutor(a.workers) as ex:
        days = list(ex.map(one, [(f, a.step_s) for f in files]))
    n = len(days)
    q = sum(d["overall"]["qualifying_quote_pct"] for d in days) / n
    s = sum(d["overall"]["sync_success_pct"] for d in days) / n
    syms = sorted({k for d in days for k in d["per_symbol"]})
    per = {k: round(float(sum(d["per_symbol"].get(k, 0) for d in days)) / n, 3) for k in syms}
    fail_q = [d["session"] for d in days if d["overall"]["qualifying_quote_pct"] < 95]
    fail_s = [d["session"] for d in days if d["overall"]["sync_success_pct"] < 95]
    worst = sorted(days, key=lambda d: d["overall"]["qualifying_quote_pct"])[:5]
    print(f"sessions {n} ({days[0]['session']} → {days[-1]['session']}), sync probe every {a.step_s}s")
    print(f"mean qualifying {q:.3f}% (D-35 ≥ 95%), mean sync {s:.3f}% (≥ 95%)")
    print(f"sessions below 95%: qualifying {len(fail_q)}, sync {len(fail_s)}")
    print("per symbol mean qualifying %:", per)
    print("worst sessions:", [(d["session"], d["overall"]) for d in worst])
    if a.json:
        Path(a.json).write_text(
            json.dumps({"days": days, "per_symbol": per, "fail_q": fail_q, "fail_s": fail_s}, indent=2)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
