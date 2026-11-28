# 运维手册（DP 附录 B，初版 2026-11-28）

给值班的研究员与管理员用。每本手册写清：什么触发它、系统已经自动做了什么、你要做什么、怎么确认恢复、哪些事不能做。
告警在运营页「任务与告警」查看并确认（确认会记录人和时间）。所有命令在仓库根目录运行。

| 手册 | 触发告警 | 演练 |
|---|---|---|
| [source-outage.md](source-outage.md) 行情源 / 证据源中断 | `source_down`、`quote_stale` | ✅ 2026-11-28 |
| [source-latency.md](source-latency.md) 新闻 / 公告源延迟 | `source_latency` | — |
| [settlement-backlog.md](settlement-backlog.md) 结算积压 | `settlement_backlog` | ✅ 2026-11-28 |
| [worker-crash.md](worker-crash.md) worker 崩溃或卡死 | 任务锁超时、死信 | ✅ 2026-11-28 |
| [pipeline-failures.md](pipeline-failures.md) 一键运行失败率升高 | `pipeline_failed` | — |
| [model-regression.md](model-regression.md) 模型退化 | `gate_regression`、`drift` | — |
| [data-corrections.md](data-corrections.md) 来源更正 / 行情更正 | 人工或自动发现 | — |
| [restricted-material.md](restricted-material.md) 疑似泄露材料 | `restricted_review` | — |
| [onboarding-blocked.md](onboarding-blocked.md) 新公司接入受阻 | `onboarding_blocked` | — |
| [corporate-actions.md](corporate-actions.md) 公司行为未入库 | `corporate_action` 或价格跳变 > 30% | — |
| [backup-restore.md](backup-restore.md) 数据库 / Parquet 恢复 | 演练或事故 | 待生产环境（2.13） |

演练记录：[drills/2026-11-28.md](drills/2026-11-28.md)（合成数据，`uv run python scripts/drill.py` 可重跑）。

通用规则：
- 预测、分析、结算、数据快照只追加新版本，任何手册都不允许手改或删除这些记录。
- 真实下单不在本系统研究服务内；交易服务的 kill switch 另有手册（Phase 7）。
