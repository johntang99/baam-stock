# 数据库 / Parquet 恢复

**节奏**：每日数据库备份（`scripts/backup_db.sh`），每日 Parquet 校验（`scripts/verify_parquet_backup.py`），每月一次恢复演练并记录用时。

**恢复步骤（演练用 staging）**
1. 新建空库，`pg_restore` 最近一次备份。
2. 跑 `scripts/db_replay.sh` 里的 SQL 断言确认结构完整。
3. 用 `scripts/verify_parquet_backup.py --manifest <清单>` 核对 Parquet 文件的校验和。
4. 记录从开始到可用的总时长。

生产与 staging 环境在 2.13 的部署文件里定义；实际环境建立后补第一次演练记录。
