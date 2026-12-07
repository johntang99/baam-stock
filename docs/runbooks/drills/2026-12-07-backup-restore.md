# 恢复演练记录 2026-12-07（生产数据库备份，OQ-107）

真实生产数据库（只读 `pg_dump`），恢复到本机临时库 `restore_drill`（演练后已删除）。

| 步骤 | 结果 | 耗时 |
|---|---|---|
| `PG_BIN=…/postgresql@17/bin scripts/backup_db.sh "$DIRECT_URL" data/backups`（pg_dump 17，服务器 17.12） | ✅ `baam-stock-20261207T075701Z.dump`，2.8 MB，`pg_restore --list` 通过，SHA-256 已写 | 约 20 s |
| 新建空库，先建 schema `trading`、`supabase_migrations`（`-n` 只恢复对象，不建 schema） | ✅ | — |
| `pg_restore --no-owner --no-privileges -n public -n trading -n supabase_migrations` | ✅ 仅 6 条预期错误：`publication "supabase_realtime" does not exist`（普通 Postgres 没有 Supabase Realtime 发布；恢复到 Supabase 项目时不会出现） | 1 s |
| 行数与生产逐表对照（predictions 48、prediction_settlements 4、daily_bars 66,213、model_versions 24、training_dataset_versions 9、source_documents 29、fundamental_snapshots 1,057、trading.audit_events 0、迁移记录 24） | ✅ 全部一致 | — |

从开始到可用：约 1 分钟（不含下载）。下次演练：2027-01（每月一次）。
