# 结算积压

**触发**：`settlement_backlog`（有 `settle_due` 任务到期超过 10 分钟仍未完成）。

**系统已经自动做的**：失败的结算任务按 2^n × 15 秒退避重试，5 次后进死信并开 `pipeline_failed` 告警；结算是幂等的，重跑不会产生重复结果。

**你要做的**
1. 确认告警；在「任务与告警」页筛选 `settle_due`，看 `last_error`。
2. 常见原因：行情没有按时到达（先看行情源手册）、worker 没在运行（看 worker 手册）。
3. 原因解决后让 worker 继续处理：`uv run sr worker --once`。
4. 死信里的结算任务由管理员在任务页点「重新入队」（会留下记录），或等下一轮人工处理。

**确认恢复**：没有逾期的 `settle_due` 后，下一次检查自动关闭告警。

**不能做**：手改 `prediction_settlements`；修正结算只能追加新的 `settlement_version`。
