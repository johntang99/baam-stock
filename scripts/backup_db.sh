#!/usr/bin/env bash
# Daily database backup (DP 2.13; runbook backup-restore.md). Usage: scripts/backup_db.sh <db-url> <out-dir>
# The URL is read from the argument or $SUPABASE_DB_URL and never printed.
set -euo pipefail
URL="${1:-${SUPABASE_DB_URL:-}}"
OUT="${2:-backups}"
[ -n "$URL" ] || { echo "usage: $0 <db-url> <out-dir>  (or set SUPABASE_DB_URL)" >&2; exit 2; }
mkdir -p "$OUT"
f="$OUT/baam-stock-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --no-privileges --file "$f" "$URL"
shasum -a 256 "$f" > "$f.sha256"
pg_restore --list "$f" > /dev/null   # the archive is readable
echo "backup $f ($(wc -c < "$f") bytes)"
find "$OUT" -name 'baam-stock-*.dump*' -mtime +30 -delete
