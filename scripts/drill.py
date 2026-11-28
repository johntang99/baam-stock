"""Runbook drill (DP 2.14): runs the four scenarios of sr.ops.drill on a scratch database built from the
migrations and seeds, prints the result and writes docs/runbooks/drills/<date>.md.

  uv run python scripts/drill.py --admin-url postgresql://postgres@127.0.0.1:55432/postgres [--no-write]

SYNTHETIC data only. The scratch database is dropped afterwards.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import UTC, datetime

import pandas as pd
import psycopg

from sr.config import repo_root
from sr.db import connect
from sr.ops.drill import run_all, to_markdown


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--admin-url", default=os.environ.get("TEST_DATABASE_URL"))
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    if not a.admin_url:
        print(
            "pass --admin-url or set TEST_DATABASE_URL (a local Postgres; a scratch database is created)",
            file=sys.stderr,
        )
        return 2
    root = repo_root()
    name = f"sr_drill_{uuid.uuid4().hex[:8]}"
    base, _, _ = a.admin_url.rpartition("/")
    with psycopg.connect(a.admin_url, autocommit=True) as c:
        c.execute(f"create database {name}")
    try:
        url = f"{base}/{name}"
        with psycopg.connect(url, autocommit=True) as c:
            for f in sorted((root / "supabase/migrations").glob("*.sql")) + sorted(
                (root / "supabase/seed").glob("*.sql")
            ):
                c.execute(f.read_text().encode())
        conn = connect(url, autocommit=True)
        fx = root / "data" / "fixtures" / "nvda_2026-12-01_1s.parquet"
        raw = pd.read_parquet(fx) if fx.exists() else None
        closes: dict[str, float | None] | None = None
        if raw is not None:
            first = raw[raw["ts"] == raw["ts"].min()]
            closes = {str(r.security_id): float((r.bid + r.ask) / 2) for r in first.itertuples()}
        scs = run_all(conn, raw, closes)
        conn.close()
    finally:
        with psycopg.connect(a.admin_url, autocommit=True) as c:
            c.execute(f"drop database if exists {name} with (force)")
    md = to_markdown(scs, datetime.now(UTC).date().isoformat())
    print(md)
    if not a.no_write:
        out = root / "docs" / "runbooks" / "drills" / f"{datetime.now(UTC).date().isoformat()}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"wrote {out.relative_to(root)}")
    return 0 if all(s.passed for s in scs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
