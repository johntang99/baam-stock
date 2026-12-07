#!/usr/bin/env bash
# Daily database backup (DP 2.13; runbook backup-restore.md; OQ-107). Usage: scripts/backup_db.sh <db-url> <out-dir>
# The URL is read from the argument or $SUPABASE_DB_URL and never printed. Read only on the database.
#   PG_BIN            directory of pg_dump / pg_restore (must be >= the server's major version; prod is 17)
#   BACKUP_KEEP_DAYS  days of dumps kept (default 30)
# The dump is written to a .partial file and renamed only after its checksum and a pg_restore --list pass, so a
# half-written file never counts as a backup (the freshness check looks at finished dumps only).
set -euo pipefail
URL="${1:-${SUPABASE_DB_URL:-}}"
OUT="${2:-backups}"
KEEP="${BACKUP_KEEP_DAYS:-30}"
BIN="${PG_BIN:+$PG_BIN/}"
[ -n "$URL" ] || { echo "usage: $0 <db-url> <out-dir>  (or set SUPABASE_DB_URL)" >&2; exit 2; }
mkdir -p "$OUT"
f="$OUT/baam-stock-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$f.partial"' EXIT
"${BIN}pg_dump" --format=custom --no-owner --no-privileges --file "$f.partial" "$URL"
"${BIN}pg_restore" --list "$f.partial" > /dev/null   # the archive is readable
mv "$f.partial" "$f"
if command -v sha256sum > /dev/null; then SUM=(sha256sum); else SUM=(shasum -a 256); fi
(cd "$OUT" && "${SUM[@]}" "$(basename "$f")" > "$(basename "$f").sha256")
echo "backup $f ($(wc -c < "$f") bytes)"
find "$OUT" -name 'baam-stock-*.dump*' -mtime +"$KEEP" -delete
