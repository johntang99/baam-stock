# 数据库 / Parquet 恢复

**节奏**：每日数据库备份（`scripts/backup_db.sh`），每日 Parquet 校验（`scripts/verify_parquet_backup.py`），每月一次恢复演练并记录用时。

**恢复步骤（演练用 staging）**
1. 新建空库，`pg_restore` 最近一次备份。
2. 跑 `scripts/db_replay.sh` 里的 SQL 断言确认结构完整。
3. 用 `scripts/verify_parquet_backup.py --manifest <清单>` 核对 Parquet 文件的校验和。
4. 记录从开始到可用的总时长。

**生产（OQ-107）**：服务器 `baam-backup.timer` 每晚 02:15 ET 运行 `scripts/backup_db.sh`（`pg_dump` 17，`PG_BIN=/usr/lib/postgresql/17/bin`；生产库为 17，旧版 pg_dump 会拒绝），成品写入 `$SR_BACKUP_DIR`，保留 30 天；08:00 ET 的数据新鲜度检查在最新成品超过 30 小时时开 `source_down` 告警（ref `backup:db`）。

**恢复到普通 Postgres 的注意点**（2026-12-07 演练）：
- 只恢复本项目的 schema：先 `create schema trading; create schema supabase_migrations;`，再 `pg_restore --no-owner --no-privileges -n public -n trading -n supabase_migrations`。
- `publication "supabase_realtime" does not exist` 的报错是预期的（Realtime 只在 Supabase 上存在）。
- 恢复后逐表核对行数（见 `drills/2026-12-07-backup-restore.md`）。

第一次演练：`drills/2026-12-07-backup-restore.md`。
