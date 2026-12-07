#!/usr/bin/env bash
# Rebuild the LOCAL research database `realdata` (real market data, research only) from scratch.
# Free sources only: the Databento files already on disk (data/databento, no new purchase), Alpaca free daily bars and
# dividends, SEC fundamentals, Cboe VIX, the filing calendar on disk (data/sec). Never touches production: the target
# must be 127.0.0.1 / localhost, and only the ALPACA_* keys and SEC_EDGAR_USER_AGENT are read from .env.local (its DIRECT_URL is production).
#
#   scripts/realdata_rebuild.sh [ADMIN_URL]        # default postgresql://postgres@127.0.0.1:55432/postgres
#
# Permanent cluster (survives scratchpad cleanups), one-time:
#   LC_ALL=en_US.UTF-8 initdb -D ~/pgdata/baam-stock -U postgres --auth=trust -E UTF8
#   printf "port = 55432\nlisten_addresses = '127.0.0.1'\nunix_socket_directories = '/tmp'\n" >> ~/pgdata/baam-stock/postgresql.conf
#   LC_ALL=en_US.UTF-8 pg_ctl -D ~/pgdata/baam-stock -l ~/pgdata/baam-stock.log start
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
ADMIN_URL="${1:-postgresql://postgres@127.0.0.1:55432/postgres}"
URL="${ADMIN_URL%/*}/realdata"
case "$URL" in
  postgresql://*@127.0.0.1:*|postgresql://*@localhost:*) ;;
  *) echo "refusing: realdata must be local, got host of $URL" >&2; exit 2 ;;
esac
FROM=2016-01-04
TO="${TO:-$(date +%Y-%m-%d)}"
STOCKS=sec_nvda,sec_amd,sec_avgo,sec_mu,sec_aapl,sec_amzn,sec_tsla,sec_spcx
PSQL=(psql -X -q -v ON_ERROR_STOP=1)

step() { echo "== $(date +%H:%M:%S) $*"; }

step "create database realdata on ${URL#*@}"
"${PSQL[@]}" "$ADMIN_URL" -c "drop database if exists realdata with (force)" -c "create database realdata"
for f in supabase/migrations/*.sql supabase/seed/*.sql; do "${PSQL[@]}" "$URL" -f "$f" >/dev/null; done

export DATABASE_URL="$URL" DIRECT_URL="$URL" MARKETDATA_PROVIDER=databento
if [ -f .env.local ]; then
  # only the Alpaca keys and the SEC User-Agent: never source .env.local (its DIRECT_URL is production)
  while IFS= read -r line; do export "${line?}"; done < <(grep -E '^(ALPACA_[A-Z_]+|SEC_EDGAR_USER_AGENT)=' .env.local || true)
fi
uv run python -c "from sr.db import connect; c=connect(); h=c.info.host; assert h in ('127.0.0.1','localhost'), h; print('writing to', h, c.info.dbname)"

step "Databento daily bars from data/databento (2018-05 on, no purchase)"
uv run sr databento load-daily | tail -3

SYMS=$(uv run python -c "from sr.config import load; print(','.join('sec_'+x.lower() for x in load('jobs')['daily_data']['bar_symbols']))")
step "Alpaca daily bars $FROM -> $TO ($SYMS)"
uv run sr horizon bars --securities "$SYMS" --from "$FROM" --to "$TO" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['counts'], 'refused:', d['refused'])"
step "Alpaca dividends"
uv run sr horizon dividends --from "$FROM" --to "$TO" | tail -3
step "Cboe VIX"
uv run sr horizon vix --backfill --from "$FROM" | tail -3
step "SEC fundamentals"
uv run sr horizon fundamentals --securities "$STOCKS" | tail -3

step "datasets close_1d / close_5d / close_20d ($STOCKS, $FROM -> $TO, filing calendar on disk)"
for t in close_1d close_5d close_20d; do
  uv run sr horizon dataset --target "$t" --securities "$STOCKS" --from "$FROM" --to "$TO" --filings \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print('$t', d.get('dataset_version_id'), d.get('rows'), d.get('exclusions'))"
done
"${PSQL[@]}" "$URL" -At -c "select 'daily_bars', count(*), count(distinct security_id), min(session_date), max(session_date) from daily_bars"
step "realdata rebuilt"
