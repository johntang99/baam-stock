# Deployment (DP 2.13) — staging and production

Status 2026-12-02: **the Supabase project is migrated (0001–0020, seed in sync); the worker server runs the worker and the daily timer (daily shadow line, OQ-88) — plus the 16:30 shadow forecasts (`horizon.enabled: true`, set at the user's request 2026-12-02).** The worker
server will be a DigitalOcean droplet (New York, Ubuntu 24.04, 8 GB / 4 vCPU), the web stays on Vercel. Before
2026-12-01 there was no staging or production environment; the files below describe how one is built. Nothing here enables real orders or trading (CLAUDE.md 交易执行).

## Environments

| | staging | production |
|---|---|---|
| Supabase project | `baam-stock-staging` | `baam-stock-prod` |
| Web (Next.js) | Vercel preview / staging domain, or the web image | Vercel production, or the web image |
| Worker | 1 container `sr worker` | 1–2 containers `sr worker` + 1 `sr live` (after D-13) |
| Data source | synthetic fixture or vendor sandbox | vendor (D-13), only after the D-13 sample passes |
| Web `DATA_SOURCE` | unset (Supabase) | unset (Supabase); `fixture` is for dev / e2e only |

## Secrets (GitHub Environments `staging` / `production`; never in the repo, image or CI logs)

`SUPABASE_DB_URL` (direct, for migrations and backups), `SUPABASE_ACCESS_TOKEN`, `NEXT_PUBLIC_SUPABASE_URL`,
`NEXT_PUBLIC_SUPABASE_ANON_KEY`, `WORKER_DATABASE_URL`, `SEC_EDGAR_USER_AGENT`, `BACKUP_BUCKET` (+ credentials of the
backup store). Alerts: the server sets `OPS_NOTIFY_CHANNEL=email` with `RESEND_API_KEY` / `RESEND_FROM` / `OPS_ALERT_EMAIL_TO`
(the recipient lives only in env files, never in the public repo); dev and tests keep `config/ops.yaml` channel `log`. LLM keys only after a paid run is approved.

## Pipeline (`.github/workflows/deploy.yml`, manual only)

1. `workflow_dispatch` with the environment (`staging` / `production`); production requires a reviewer approval
   on the GitHub Environment.
2. Gate: the CI run of the same commit must be green.
3. Migrations: `supabase db push --db-url "$SUPABASE_DB_URL"` (append-only migrations; a failed one stops the job).
4. Worker image: build `infra/docker/worker.Dockerfile`, push to GHCR tagged with the commit SHA.
5. Web: deploy with the platform CLI (Vercel) or the same image approach; set the env vars above.
6. Smoke check: `/login` answers 200; `sr worker --once` drains with no dead jobs.

## Backups

- Database: `scripts/backup_db.sh` daily (`pg_dump -Fc`), kept 30 days; the restore is drilled monthly
  (`docs/runbooks/backup-restore.md`).
- Parquet (1-second layer, backfill, evidence store): `scripts/verify_parquet_backup.py` writes a SHA-256 manifest
  of every file and verifies a copy against it; run daily after the copy job.

## Worker server (DigitalOcean droplet `baam-worker`, created 2026-12-01)

NYC1, Ubuntu 24.04, Basic Regular 8 GB / 4 vCPU / 160 GB. The address lives only in the operators' notes (the repo is
public). Set up on 2026-12-01:
- Hardening: ufw allows SSH only; key-only login (no passwords, root by key only); fail2ban; unattended security
  upgrades; 4 GB swap; clock in UTC. Login keys: the owner's key and the deploy key `baam-stock deploy`.
- User `baam`; code at `/home/baam/baam-stock` (git clone of `main`, `uv sync --frozen`).
- Secrets in `/home/baam/baam.env` (chmod 600): database URLs, DATABENTO_API_KEY, SEC_EDGAR_USER_AGENT, the Resend
  keys, OPS_ALERT_EMAIL_TO, plus `MARKETDATA_PROVIDER=databento`, `LLM_PROVIDER=fake`, `OPS_NOTIFY_CHANNEL=email`.
  No LLM keys and no broker keys.
- `infra/systemd/baam-worker.service` installed **disabled**. Smoke check passed: Supabase reachable at 0018,
  `sr worker --once` drains an empty queue, the notifier resolves to email.
- Still to do before enabling: real-data models registered in the remote database, daily bars loaded, the Databento
  cache (or a daily update job) on the server, and the slot / live units. Databento live was declined (2026-12-05, ~$3,180/month;
  OQ-85); its live switch stays off and the live candidate is Alpaca SIP. Real orders stay off (CLAUDE.md 交易执行).

### Daily shadow line (OQ-88, contract-1.4) — rollout steps, each confirmed by the user first

The research tool runs the 16:30 daily-horizon forecasts in shadow on free data (no live quote feed, no trading):
1. Remote database: back up, then apply 0019 and 0020 (one transaction per migration with its
   `supabase_migrations.schema_migrations` row, as for 0004–0018) and sync the seed (`src_alpaca`).
2. History: load daily bars (`sr databento load-daily` from the cache, then `sr daily` jobs append Alpaca bars),
   fundamentals (`sr horizon fundamentals`) and the filing calendar (`sr filings sync`, on the server's disk).
3. Models: build the horizon datasets on the remote data and train hz-0.2 per target on the server, so the artifacts
   sit on the server's disk (the forecast checks each artifact's SHA-256). They stay `candidate` / `internal_shadow`.
4. Server: `git pull && uv sync --frozen`; add `ALPACA_PAPER_KEY_ID` / `ALPACA_PAPER_SECRET_KEY` to `baam.env`
   (market data only); install `baam-daily.service` + `baam-daily.timer`; enable the worker and the timer.
5. A person sets `config/horizon.yaml enabled: true` (committed, then pulled on the server). Until then the timer only
   refreshes data; nothing is forecast.

Done 2026-12-02 (user's go for steps 1–4): 0019 was already applied on 2026-12-01 (backup `remote_pre_0019_*`); backup
`data/backups/remote_pre_0020_*.dump`, then 0020 + `src_alpaca`; 36,268 Databento daily bars + 51 Alpaca bars
(11-27 → 12-01), 598 fundamentals; on the server: code at e0e8de5, Alpaca keys in `baam.env`, filing calendar synced,
hz-0.2 datasets (2018-05-01 → 2026-12-01) and models trained for close_1d / 5d / 20d (all `candidate`, holdout BSS
−0.024 / −0.003 / −0.074, i.e. no edge), `baam-worker` and `baam-daily.timer` enabled. A manual `sr daily` run queued
and finished 12-01's three data jobs on the first attempt. Step 5 (horizon.enabled) is the user's.
Done 2026-12-02 (step 5, at the user's request): `horizon.enabled: true` committed and pulled on the server; the daily
job list now adds the 16:30 horizon_publish and horizon_settle jobs (shadow forecasts only).

### 23/5 (contract-1.5, migration 0021; MP §13) — needs the user's go

1. Remote database: back up (`remote_pre_0021_*`), then apply 0021 in one transaction with its
   `supabase_migrations.schema_migrations` row. It only adds enum values and columns and backfills `trade_date` /
   `target_trade_date` from `trading_sessions`.
2. Server: `git pull && uv sync --frozen`; install `baam-archive.service` + `baam-archive.timer` (08:00 ET Mon–Sat;
   Alpaca keys from `baam.env`, already present); enable the timer. Output: `data/archive/overnight/<trade_date>/`
   on the server's disk (about 25 MB a day before the overnight session; back it up with the Databento raw backup).
3. First real overnight session: trade date 2026-12-07 (Sunday 12-06 21:00 ET); archived Tuesday 12-08 08:00 ET.
   Check its manifest: `regime nms_23x5` and rows in `bars_1m.overnight.parquet`. A warning "no overnight bars"
   means Alpaca's free SIP history does not carry the overnight session (D-58: then decide on a source; paid = approval).

Done 2026-12-03 (user's go): backup `data/backups/remote_pre_0021_20261203_1249.dump`; 0021 applied in one transaction with
its migration row (remote `reference_quotes` had 0 rows and no next_regular_session forecasts, so the backfill was empty;
`sr_trade_date` / `sr_next_regular_trade_date` checked). Server at c9c1c65, worker restarted, `baam-archive.timer`
enabled; a manual run archived 2026-12-02 (legacy regime: 12,048 one-minute bars, 2.53 M extended-hours quotes, 2 min).

Update the code: `sudo -u baam git -C /home/baam/baam-stock pull && sudo -u baam uv sync --frozen`, then
`systemctl restart baam-worker` if it is enabled.

## Remote migration log

- 2026-12-01: the remote project had only 0001–0003 (with the seed of that time). Backup first
  (`data/backups/remote_pre_0004_*.dump`, public + supabase_migrations). Rehearsed on a restored copy: 0004–0018
  applied, then the seed synced (every seed insert as `on conflict do nothing`; TSM / MRVL coverage_tier batch2 →
  inactive, as in 3.08); schema and seed tables identical to a fresh build. Then applied to Supabase the same way, one
  transaction per migration together with its `supabase_migrations.schema_migrations` row. Verified: schema diff 0
  lines against a fresh build (public + trading); seed tables identical (compared in UTC). Old v1 industry templates stay
  (versioned history).
- 2026-12-04 (02:30 UTC; user's go 2026-12-03): 0022 `onboarding_alert_text` applied in one transaction with its
  `schema_migrations` row. Function-only change (`block_onboarding` writes the English alert); the old definition is
  saved in `data/backups/remote_pre_0022_block_onboarding_20261204_0230.sql`. Grants unchanged (authenticated execute).
  No server restart needed: the worker does not call this function.
- 2026-12-04 (13:17 UTC; user's go for contract-1.6 / batch3, OQ-92): backup `data/backups/remote_pre_0023_20261204_1317.dump`
  (+ .sha256); 0023 `batch3` applied in one transaction with its `schema_migrations` row; seed synced with every insert
  `on conflict do nothing` (new: AAPL, AMZN, TSLA as batch3, MSFT, GOOGL, META as peer_only, megacap_peer_v1 baskets for
  the three, bm_qqq_ref). Data from the Mac: `sr horizon bars` 12,966 Alpaca daily bars (6 tickers × 2,161 sessions,
  2018-05-01 → 2026-12-03, no refused splits), `sr horizon fundamentals` for the three. Still to do on the server after
  the code is pulled: `sr filings sync` (calendar on its disk), restart the worker, `sr daily` (queues the new stocks).
  Done 2026-12-04 13:40 UTC (user's go): server at c746386, `sr filings sync` (19 tickers incl. the six new), worker
  restarted, `sr daily 2026-12-04` queued horizon_publish for AAPL / AMZN / TSLA; today's already-queued
  fundamentals_sync and bars_daily jobs (queued 08:00 with the old lists) had their payload lists widened to the new
  config lists while still `queued`.
- 2026-12-04 (user's go; OQ-94): SPCX seed rows synced (`on conflict do nothing`), 121 Alpaca bars from the 2026-06-12
  listing and 4 SEC facts loaded from the Mac; server at 0dbfd00, filing calendar re-synced (20 tickers), worker
  restarted, `sr daily 2026-12-04` queued horizon_publish for SPCX; today's queued fundamentals_sync / bars_daily
  payloads widened with SPCX while still `queued`.
- 2026-12-04 (user's go; OQ-95, OQ-96): `baam-live.timer` (Mon–Fri 09:00 ET, IEX move alerts by email) and
  `baam-news.timer` (every 2 min, Alpaca free news → evidence) installed and enabled; `SR_ALPACA_LIVE=1` and
  `SR_ALPACA_NEWS=1` in baam.env; data source row `src_alpaca_news` inserted on the remote database; first poll 19 items.
- 2026-12-04 (user's go; OQ-97): migration 0024 (`source_document_versions.title`, view `stock_headlines`) applied to
  the remote database and recorded in `supabase_migrations.schema_migrations` (backup
  `data/backups/remote_pre_0024_20261205_0257.dump` of the two document tables); server at a069728;
  `sr news --backfill-titles` filled 21 titles.

### Shadow models: pooled 8-stock Platt (OQ-98) — done 2026-12-05 (user's go)
Server pulled to 904442d. Datasets on the remote data (8 published securities, 2018-05-01 → 2026-12-04, `--filings`):
close_1d `ds_01M93FMFXQPCG65WWFJDYNTH5A`, close_5d `ds_01M93FZT47MK4JDGV1G3ND4VHK`, close_20d `ds_01M93GAZXT4GDGBP25F5BHTMAW`.
hz-0.2 models trained with Platt calibration and moved to `shadow` at once (`sr model shadow`, actor `baam_researcher`,
run by Claude at the user's request): close_1d `mdl_01M93GBPN50AWQ81FDXFJQ758V` (holdout BSS +0.0005 [−0.0021, 0.0030]),
close_5d `mdl_01M93GBYJBK5SP270HHX2C6Z0D` (−0.0221 [−0.0376, −0.0082]), close_20d `mdl_01M93GC63T6VQF484ZTH22CPMK`
(+0.0117 [−0.0156, 0.0387]). The isotonic models stay primary; from the next 16:30 run each forecast gets a shadow
twin, compared by `sr horizon scorecard` (`shadow_vs_primary`).


## Shadow models: mv-0.1 move-size intervals (OQ-100) — done 2026-12-05
- Server at 217cdfa. `sr horizon train --features hz-0.2 --move-model` on the pooled 8-stock datasets of OQ-98, each
  moved to shadow at once (`sr model shadow … --actor baam_researcher --role researcher`):
  close_1d mdl_01M94CR6CWBPTH5SA32VEEY8T0, close_5d mdl_01M94CVNQ67FEN77XZD0GGKJWZ, close_20d mdl_01M94D115EVZMBPSD4ZJBQ394H.
- Holdout pinball loss mv-0.1 vs sigma-h reference: 1d 0.6063 / 0.6086, 5d 1.4363 / 1.4438, 20d 3.0013 / 3.0799;
  p10–p90 coverage 79 % / 76 % / 82 % (sigma-h 79 % / 81 % / 85 %).
- Primary models unchanged (isotonic hz-0.2); the OQ-98 Platt shadows stay. Smoke test: NVDA 2026-12-04 published
  inside a transaction and rolled back — every target got an mv-0.1 interval with its sigma-h reference.
- First shadow intervals with the 16:30 run of Mon 2026-12-07; `sr horizon scorecard` → `intervals`.

## 2016 history, mv-0.1 shadows on it, weekly report (OQ-101, OQ-105) — done 2026-12-05/06
- Production: Alpaca 2016-01-04 → 2018-04-30 daily bars for 23 symbols (written 2026-12-05 by a mis-targeted local
  run, checked and kept at the user's choice, OQ-105); Cboe VIX backfilled from 2016-01-04 (586 sessions).
- Server at 2bea188. 2016-based pooled datasets ds_01M94R9N7J6YP9YMZ8WCGNJB6R (1d), ds_01M94RQ42FAHRM97T2VAHECZMP (5d),
  ds_01M94S4F57CMPQTXP5TNEQZAZA (20d); `--move-model` shadows mdl_01M94S8FWGZZW47CPKKZ0WTD0P (1d; a candidate for about
  a minute before `sr model shadow`, no forecast ran meanwhile), mdl_01M94SDBYW4482YEYQ796J1JG1 (5d),
  mdl_01M94SKP914E7RHCK8EWVKWM23 (20d). Each target: primary (isotonic, unchanged) + 3 shadows (OQ-98 Platt, OQ-100
  mv-0.1 on 2018+, mv-0.1 on 2016+). Rolled-back smoke publish for NVDA 2026-12-04: all shadows publish, mv-0.1 intervals.
- `baam-worker` restarted (it had run since 2026-12-04 14:10 UTC, before the OQ-98/100 code); `baam-weekly.timer`
  installed and enabled (Mon 08:30 ET); one test mail sent. `sr daily` now also runs the freshness check.

## Main 1-day and 20-day models switched to Platt (OQ-113) — done 2026-12-09 (user's go: "go with A")
- Server at 2bea188 (unchanged). `sr horizon train --features hz-0.2` (Platt, `horizon.yaml model.calibration`) on the
  2016-based pooled datasets: close_1d `mdl_01M9CP5MZY65P1XW0DK4B3K761` (ds_01M94R9N7J6YP9YMZ8WCGNJB6R), close_20d
  `mdl_01M9CP5SGDN6E1BXGWX8Z070ZQ` (ds_01M94S4F57CMPQTXP5TNEQZAZA). Retraining on the 2018 datasets returned the existing
  OQ-98 shadow (training is idempotent), hence the 2016 datasets.
- No deployment row: like the isotonic models before them they are main as the newest non-shadow model
  (`sr.horizon.forecast.primary_model`); the gate path (`model_submit_for_approval`) needs a gate pass, which no daily
  model has.
- The isotonic models went to shadow (`sr model shadow`, actor `baam_researcher`): close_1d
  `mdl_01M8TDJ1JQ1ZES2NQXERYEDAJ7`, close_20d `mdl_01M8TDXXWD479CWJZNWBE4QZJG`; they keep being scored. close_5d unchanged
  (isotonic main; its Platt model was worse on the holdout, OQ-98).
- Smoke publish for all 8 stocks on 2026-12-08 inside a transaction, rolled back: MU flat 0.26 (1d) / 0.13 (20d), NVDA
  20d outperform 0.39, no class at the 1 % floor, every stock its own probabilities. First live forecasts: 16:30 ET 2026-12-09.

## Main 5-day model switched to Platt (OQ-113 follow-up) — done 2026-12-14 (user: "switch the 5-day main model to Platt")
- Server at 2bea188 (unchanged). `sr horizon train --target close_5d --dataset ds_01M94RQ42FAHRM97T2VAHECZMP --features hz-0.2`
  (Platt, 2016-based pooled dataset) → `mdl_01M9VCTD9TBJ4R92HY04EXKWH3`, main as the newest non-shadow model (no deployment row).
- The isotonic model `mdl_01M8TDR092R26BRF5NQ13BP7J8` went to shadow (`sr model shadow`, actor `baam_researcher`) and stays scored.
- Smoke publish of 2026-12-14 for all 8 stocks inside a transaction, rolled back: every stock its own probabilities (outperform
  0.37–0.44, flat 0.19–0.32), no class at the 1 % floor, mv-style interval present.
- Caveat recorded in OQ-98: on its holdout pooled Platt close_5d was worse than class_frequency (+0.0155 [0.0058, 0.0256]); the
  isotonic one was too (+0.0072). The live close_5d observation clock restarts; the 16:30 run of 2026-12-14 was still isotonic,
  first Platt 5-day main forecasts: 16:30 ET 2026-12-15.

## Shadow: flat from move range (OQ-114) — done 2026-12-15 (user: "yes, run idea 1")
- Server at 821895a. close_1d `mdl_01M9W93SJB92RYS4JBCB1YRT6B`, close_20d `mdl_01M9W9A7ZX4WCH9XK18Z20JYCY`, both moved to
  shadow. Worker restarted through its `Restart=always` policy (TERM to its own process while no job ran). Smoke publish of
  2026-12-14 inside a transaction, rolled back: 16 fr-0.1 rows, main models unchanged (MU 1d flat 0.195, SPCX 0.291).
  First live fr-0.1 forecasts: 16:30 ET 2026-12-15.

Needs the user's go and the fr-0.1 code on the server (`git pull`; no migration). As `baam`:
```bash
cd ~/baam-stock && git pull && set -a && . ~/baam.env && set +a
~/.local/bin/uv run --frozen sr horizon train --target close_1d --dataset ds_01M94R9N7J6YP9YMZ8WCGNJB6R --features hz-0.2 --move-model --flat-from-range
~/.local/bin/uv run --frozen sr horizon train --target close_20d --dataset ds_01M94S4F57CMPQTXP5TNEQZAZA --features hz-0.2 --move-model --flat-from-range
# move each new model_version_id from the output to shadow at once (primary_model already skips fr-0.1 models)
~/.local/bin/uv run --frozen sr model shadow <mdl_1d> --actor baam_researcher --role researcher --note "fr-0.1 flat from move range (OQ-114)"
~/.local/bin/uv run --frozen sr model shadow <mdl_20d> --actor baam_researcher --role researcher --note "fr-0.1 flat from move range (OQ-114)"
```
Then restart `baam-worker` (new code) and check the next 16:30 run: one extra shadow forecast per stock for close_1d
and close_20d, `interval.method` mv-0.1, flat differing from the main model's. Scored by `sr horizon scorecard`.

## Nightly database backup (OQ-107) — server rollout pending
1. root: PostgreSQL's apt repository and `postgresql-client-17` (`apt install postgresql-common && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y && apt install postgresql-client-17`); the binaries land in `/usr/lib/postgresql/17/bin` (the default `pg_dump` 16 refuses the 17.12 server).
2. baam: `mkdir -p ~/backup/db && chmod 700 ~/backup/db`, add `SR_BACKUP_DIR=/home/baam/backup/db` to `~/baam.env`, `git pull`, run `systemctl start baam-backup.service` once and check the dump.
3. root: copy `infra/systemd/baam-backup.*` to `/etc/systemd/system/`, `systemctl daemon-reload && systemctl enable --now baam-backup.timer`; restart `baam-worker` (new code).
First backup and restore drill were taken from the Mac on 2026-12-07 (`data/backups/baam-stock-20261207T075701Z.dump`, drill record in `docs/runbooks/drills/`).

