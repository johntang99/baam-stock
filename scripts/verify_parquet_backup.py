"""Parquet backup manifest and check (DP 2.13; runbook backup-restore.md).

  uv run python scripts/verify_parquet_backup.py --make  --root data --manifest backups/parquet.json
  uv run python scripts/verify_parquet_backup.py --check --root /mnt/backup/data --manifest backups/parquet.json

`--make` records path, size and SHA-256 of every *.parquet under root; `--check` verifies a copy against it and
exits 1 on any missing or changed file. Parquet parts are immutable, so a changed hash is always a fault.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def digest(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make(root: Path) -> dict[str, dict[str, object]]:
    return {
        str(p.relative_to(root)): {"size": p.stat().st_size, "sha256": digest(p)}
        for p in sorted(root.rglob("*.parquet"))
    }


def check(root: Path, manifest: dict[str, dict[str, object]]) -> list[str]:
    problems = []
    for rel, want in manifest.items():
        p = root / rel
        if not p.exists():
            problems.append(f"missing {rel}")
        elif p.stat().st_size != want["size"] or digest(p) != want["sha256"]:
            problems.append(f"changed {rel}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--make", action="store_true")
    g.add_argument("--check", action="store_true")
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--manifest", required=True, type=Path)
    a = ap.parse_args(argv)
    if a.make:
        m = make(a.root)
        a.manifest.parent.mkdir(parents=True, exist_ok=True)
        a.manifest.write_text(json.dumps(m, indent=1))
        print(f"{len(m)} files recorded")
        return 0
    probs = check(a.root, json.loads(a.manifest.read_text()))
    for x in probs:
        print(x, file=sys.stderr)
    print(f"checked; {len(probs)} problems")
    return 1 if probs else 0


if __name__ == "__main__":
    raise SystemExit(main())
