# Deployment (DP 2.13) — staging and production

Status 2026-11-28: **defined, not deployed.** There is no staging or production environment yet; the files below
describe how one is built. Nothing here enables real orders or trading (CLAUDE.md 交易执行).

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
backup store). Optional: `SLACK_WEBHOOK_URL` or `RESEND_API_KEY` / `RESEND_FROM` / `OPS_ALERT_EMAIL_TO` when
`config/ops.yaml` notify.channel is switched on. LLM keys only after a paid run is approved.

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
