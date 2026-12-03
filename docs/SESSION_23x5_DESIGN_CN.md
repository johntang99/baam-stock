# 23/5 交易制度下的系统设计变更（session-0.1）

**版本** `session-0.1` · 2026-12-03 · 对应 `plan-0.8` / `contract-0.8` / `phases-0.8`
**性质**：设计变更，不含代码。新增决策 D-49～D-60（MP §9）、契约追加 DC §3.11、验收用例 AC-62～AC-75（DP「0.8 增量」）。
**原则**：全部为**追加式**变更。已有目标（`regular_60m`、`regular_60m_move`、`regular_to_close`、`next_regular_session`）的含义与字段不变；已写好的 Phase 0/1 代码只需追加迁移与配置，不需要推倒重来。

> 本系统面向内部研究与验证，不接入交易执行，不构成投资建议。

---

## 0. 事实核对（2026-12-03 检索）

| 项 | 你提供的信息 | 核对结果 | 来源 |
|---|---|---|---|
| 启动时间 | 2026-12-06（周日）21:00 ET | **一致**，但仍是**有条件**的：以 SIP（合并行情）就绪及 SEC 规则为准。SEC 已有条件批准 5 家交易所；若 SIP 赶不上，24X 交易所的备选日期为 2027-01-24 | Nasdaq 23/5 信息页；WilmerHale；Databento |
| 参与交易所 | Nasdaq、NYSE Arca | **不止两家**：Nasdaq、NYSE Arca、Cboe EDGX、MEMX、24X。**NYSE 主板不参与**（保持原时间）；Nasdaq PSX、Cboe BZX/BYX/EDGA 也不参与；期权交易所时间不变 | Alpaca 公告页；Databento |
| 夜盘 | 21:00–03:55 | Nasdaq FAQ 写夜盘交易到 **03:55**；Databento/Massive/WilmerHale 写 21:00–04:00（Nasdaq 夜间时段到 04:00，最后 5 分钟为切换）。**系统按 21:00–03:55 交易 + 03:55–04:00 切换处理** | Nasdaq FAQ；Databento |
| 盘前 / 正常 / 盘后 | 04:00–09:30 / 09:30–16:00 / 16:00–20:00 | **一致** | 全部来源 |
| 每日休市 | 20:00–21:00 | **一致**。此时段交易所和 SIP 都不发布合并行情；部分夜盘 ATS（如 Blue Ocean）仍在交易 | Databento |
| 每周 | 周日 21:00 至周五 20:00 | **一致**。补充：若周一至周四为假日，则在**假日当晚 21:00** 开始交易 | Nasdaq FAQ |
| 官方开盘 / 收盘 | 不变 | **一致**：开盘竞价 09:30、收盘竞价 16:00 不变；日线 OHLC 仍按正常时段；夜盘成交带 Form T 标记，**不更新最后成交价与当日最高/最低** | Massive；Databento |
| **交易日归属（你的信息未提及，影响最大）** | — | SIP/Nasdaq：**21:00 起的成交归入下一个交易日**。例：周日 21:30 的成交属于周一的交易日；"周一"交易日 = 周日 21:00 至周一 20:00。FINRA TRF 在 20:00 切日 | Nasdaq FAQ；Massive；Databento |
| 夜盘价格保护 | — | 夜盘不用 LULD 暂停，而用**静态价格带**（参考价上下 20%，最少 $3），不触发暂停；**只允许限价单**（Nasdaq 另拒绝偏离参考价 > 10% 的限价单）；Rule 611 防穿价只在 09:30–16:00 适用，夜盘可能出现"穿价"成交；盘中的监管停牌夜间不恢复 | WilmerHale；Databento |
| 夜盘流动性 | — | 2026 年 8 月夜盘约占全市场成交股数 0.9%（同比 +359%），前 10 只股票占 43% | Databento；WilmerHale |
| Fidelity | 年底前 07:00–20:00；2027Q1 每天约 16 小时；夏季前 22 小时；之后 23 小时 | **第一阶段已证实**：Fidelity 官方 X 回复称 2027Q1 把盘前从 07:00–09:28 提前到 04:00–09:30；多家媒体确认 Fidelity 不参与 12-06 启动。22 小时 / 23 小时两阶段**只在二手报道中看到，未找到官方原文**；公司账户是否同步开通仍未确认 | Fidelity X；Yahoo Finance；AOL |

**对设计的含义**：
1. "下一交易时段"不能再靠"日历日 + 1"推算，必须用**交易日（trade_date）**规则；
2. 夜盘行情从 12-06 起才进入 SIP，**之前没有同口径历史**，夜盘模型只能从零积累样本；
3. 夜盘价格不更新官方价，结算必须用 NBBO 中间价或官方开收盘价，不能用"最后成交价"。

---

## 1. 时段模型与交易日（D-49）

### 1.1 每个交易日的时段段落（美东时间）

一个交易日（`trade_date = D`）由以下段落组成，按发生先后：

| 段落 `session_tag` | 时间 | 说明 |
|---|---|---|
| `overnight` | D−1 日 21:00 – D 日 03:55 | 新增。周一的 overnight 从周日 21:00 开始 |
| `transition` | 03:55 – 04:00 | 切换间隔，不发布预测、不起算、不结算 |
| `pre_market` | 04:00 – 09:30 | 原有（原系统只用 07:00 以后的部分作分析） |
| `regular` | 09:30 – 16:00 | 原有；半日市 09:30–13:00 |
| `post_market` | 16:00 – 20:00 | 原有；半日市盘后结束时间待核（`to_verify`） |
| `break` | 20:00 – 21:00 | 每日休市；合并行情无数据 |
| `closed` | 周五 20:00 – 周日 21:00、全日休市 | |

规则：
- **交易日在 21:00 ET 切换**（跟随 SIP；"每个时段以结束那一天命名"）。存储一律 UTC，`trade_date` 作为独立 `date` 字段存，不从时间戳反推。
- 全日休市（如圣诞）：前一交易日 20:00 起到假日当晚 21:00 为 `closed`；假日当晚 21:00 开始下一个交易日的 overnight。
- 半日市：regular 13:00 结束；盘后、次日夜盘起止以交易所公告为准，写入 `calendar_overrides.yaml`。
- **制度生效日可配置**：`regime_effective_from = 2026-12-06T21:00 ET`（`regime = nms_23x5`），之前为 `legacy`（只有 04:00–20:00 + ATS 夜盘）。若交易所推迟（例如到 2027-01-24），只改配置。
- 日历版本升为 `cal-0.2`；`exchange_calendars` 只给 regular 段，其余段落由我们自己的 `session_segments` 生成并用单元测试锁定。

### 1.2 "下一交易时段"的新含义

原定义 `next_regular_session`（D-10）是"不早于 09:31 的首组同步合格报价 → 当日官方收盘"。**这个窗口本身不变**，变的是"哪一天算下一个"：

| 发布时间（ET） | 旧做法（日历日） | 新规则（按交易日） |
|---|---|---|
| 周一 16:30 | 周二 regular | 周二 regular（相同） |
| 周一 22:00 | 周二 regular | 周二 regular —— 但此时**已经处于周二交易日的 overnight 段**，"下一个"若按"当前交易日之后"会错推到周三 |
| 周二 02:00 | 周二 regular | 周二 regular |
| 周五 19:00 | 下周一 | 下周一 |

**新规则**：预测在发布时显式写入 `target_trade_date`（锁定），不再在结算时推算。
`target_trade_date` = 发布时刻之后**第一个尚未开始 regular 段**的交易日。
同时，`next_regular_session` 预测增加 `information_gap_min`（发布到 09:31 之间还有多少分钟可交易时间），因为 16:30 发出的展望与 08:30 发出的展望，中间隔着的 overnight/pre 交易信息完全不同，两者分开评分（按槽位分组即可，`s1630_next` 与 `s0830_pre_open` 已是不同槽位）。

---

## 2. 23/5 数据采集（D-50）

### 2.1 采集范围

| 数据 | 原范围 | 新范围 | 说明 |
|---|---|---|---|
| 个股与篮子 NBBO、成交、1 分钟 K 线 | 04:00–20:00（实际使用 regular） | **全部段落**（周日 21:00–周五 20:00） | 每条带 `session_tag`、`trade_date`、`venue_scope` |
| 参考品种 QQQ/SPY/SMH/^VIX | regular | QQQ/SPY/SMH 全部段落；^VIX 仍按其自身时间 | |
| 跨市场品种（§7） | 无 | 新增 | |
| 新闻、公告、政策 | 全天采集 | 不变；增加"发布于哪个段落"的标签 | 夜间发布的新闻现在会立刻反映在夜盘价格上 |

### 2.2 行情字段新增

- `session_tag`：上表 7 个值之一（原 `session_type` 枚举追加 `overnight`、`transition`、`break`）。
- `trade_date`：按 §1.1 规则。
- `venue_scope`：`sip_nms`（12-06 后的合并行情，主口径）、`ats_overnight`（Blue Ocean 等 ATS 专有数据，12-06 前的唯一夜盘来源；12-06 后作补充）、`combined`。**训练与结算只用 `sip_nms`**；`ats_overnight` 只作夜盘预训练实验（标记，不混入主数据集）。
- `is_form_t`：夜盘/延长时段成交标记。
- `quality_flags` 追加：`thin_liquidity`、`outside_overnight_band`、`session_transition`、`ats_only`、`no_sip_dissemination`（break 段）。
- 日线：存两套——`regular_ohlc`（官方口径，原样）与 `full_day_volume`（23 小时总量）；**日线 VWAP 只用 regular**（与 Massive 新口径一致）。

### 2.3 分时段合格报价规则（`qr-0.2`）

regular 段沿用 D-12（`qr-0.1`）。延长时段价差天然大，用同一阈值会让夜盘几乎全部"不合格"，因此按段落分配置：

| 参数 | regular | pre_market / post_market | overnight |
|---|---|---|---|
| 最大价差 | ≤ 20bp 且 ≤ 近 20 分钟中位 × 5 | ≤ 60bp 且 ≤ 同段近 20 日同分钟桶中位 × 4 | ≤ 100bp 且 ≤ 同段近 20 日同分钟桶中位 × 4 |
| 报价年龄 | ≤ 5s | ≤ 15s | ≤ 30s |
| 同步容差（个股 vs 篮子成分） | 2s | 5s | 10s |
| 结算容差（目标时点之后） | 30s | 60s | 120s |
| 其他 | 非停牌、非 LULD 暂停 | 同左 | 在夜盘价格带内、非停牌 |

所有数字为 `proposed`，第一周真实数据回来后用 `validate_sample.py --session overnight` 重新标定（D-60 的检查清单）。

---

## 3. 预测目标与结算重新定义（D-51）

### 3.1 目标一览

| target_id | 状态 | 窗口 | 起算 | 结算 | 适用段落 |
|---|---|---|---|---|---|
| `regular_60m` / `regular_60m_move` | **不变** | 60 分钟 | 发布后首组同步合格报价 | t0+60m 后首组同步合格报价（30s） | regular |
| `regular_to_close` | **不变** | 至 16:00 | 同上 | 官方收盘价（D-11，16:00 官方收盘制度不变） | regular |
| `next_regular_session` | **定义不变，日期规则改** | `target_trade_date` 的 09:31 → 官方收盘 | 不早于 09:31 的首组同步合格报价（D-10） | 官方收盘价 | 任何段落发布；`target_trade_date` 锁定 |
| `rolling_60m` / `rolling_60m_move` | **新增** | 60 分钟 | 发布后首组**按本段规则**同步合格的报价 | t0+60m 后首组合格报价（按本段结算容差） | overnight、pre_market、post_market（各自独立模型） |
| `to_next_open` | **新增** | 发布 → `target_trade_date` 官方开盘价 | 发布后首组合格报价 | 官方开盘价（09:30 开盘竞价） | post_market、overnight、pre_market |
| `overnight_gap` | 原为可选，**正式定义** | 上一交易日官方收盘 → 官方开盘 | 官方收盘价 | 官方开盘价 | 只在 16:30 槽位发布；并分解为 post / overnight / pre 三段贡献（只作分析，不计分） |

### 3.2 窗口边界规则

- **窗口不得跨越段落边界**：`rolling_60m` 要求 `t0 + 60m + 结算容差 ≤ 本段结束`。具体：不跨 03:55（transition）、09:30（开盘竞价）、16:00（收盘竞价）、20:00（break）。最后不足 60 分钟的那段时间不发 60m 预测（记 `not_scheduled`，不算弃预测）。
  理由：开收盘竞价与 break 会造成价格跳变与无报价，跨越它们的收益不是同一种市场状态。
- 跨段落的需求由 `to_next_open`、`overnight_gap`、`next_regular_session` 覆盖。
- **结算价格**：延长时段一律用 NBBO 中间价（夜盘成交不更新官方价、且可能穿价）；开收盘用官方价。**禁止**用最后成交价结算。
- **基准（相对收益）**：regular 用同行篮子（D-08）。延长时段篮子成分常常没有合格报价，因此 `benchmark_mode` 在发布时锁定：
  - 篮子中合格成分 ≥ 8 只 → `peer_basket_liquid`（只用当时合格的成分，等权）；
  - 否则 → `etf_proxy`（SMH 或 QQQ 中间价）；
  - 两者都不可得 → `absolute`（只预测个股自身收益），并在界面标"无基准"。
  三种模式分开评分，不混合。
- **停牌与价格带**：夜盘停牌不恢复，窗口内出现停牌 → `unsettleable/overnight_halt`；报价触及夜盘价格带 → 标 `outside_overnight_band`，结算有效但单独统计。
- **新增弃预测/无效原因**：`abstain_reason` 追加 `thin_liquidity`、`session_boundary`、`session_model_missing`、`regime_not_active`；`invalid_reason` 追加 `thin_liquidity`、`session_transition`、`overnight_halt`、`no_sip_dissemination`。

### 3.3 预测时刻表 `sched-0.2`（D-55）

regular 段槽位与 `sched-0.1` 完全相同（仍是主评分点）。新增延长时段槽位，每个都在自己的段落组内作为主评分样本（`is_primary = true`，`group_key = session:<tag>`），**不与 regular 混合计分**：

| 段落 | 槽位（ET） | 目标 |
|---|---|---|
| post_market | 16:30（原盘后展望，追加）、17:30、18:30 | `rolling_60m` + `rolling_60m_move`；16:30 另发 `to_next_open`、`overnight_gap`、`next_regular_session` |
| overnight | 21:30、22:30、23:30、00:30、01:30、02:30 | `rolling_60m` + `rolling_60m_move`；21:30、02:30 另发 `to_next_open` |
| pre_market | 04:15、05:15、06:15、07:15、08:15 | `rolling_60m` + `rolling_60m_move`；08:30 原盘前展望不变，另发 `to_next_open` |

另外，**内部连续 60 分钟预测曲线**（你提到的"全天候持续生成未来一小时预测曲线及置信区间"）：每 5 分钟生成一次 `rolling_60m` + `rolling_60m_move`（`sampling_rule = scheduled_5m`，不进主评分），在股票页显示为一条随时间滚动的"未来 60 分钟"扇形区间（p10/p50/p90），与实际路径叠加（沿用 D-44 的对照视图，按段落着色）。流动性为红色时不画方向，只画区间并标"夜盘流动性不足"。

---

## 4. 分时段模型参数（D-52）

**核心规则：regular 训练出来的参数不得直接用于其他段落。**

| 项 | 规则 |
|---|---|
| 模型范围 | `model_versions` 新增 `session_scope ∈ {regular, pre_market, post_market, overnight}`；一条预测只能使用 `session_scope` 与其发布段落相同的模型。部署检查与发布时双重校验，不符 → `abstained/session_model_missing` |
| 波动估计 | `sigma-0.2`：EWMA 按"段落 × 段内分钟桶"分别估计（夜盘 00:30 的波动不与 regular 10:00 共用）；夜盘样本不足 20 个交易日时，σ̂ 不可得 → 弃预测 |
| 阈值 | `k` 按段落分别设置（初始都为 0.25），写入 `locked` |
| 校准 | 每段独立校准版本 |
| 跨段共享 | 允许"共享特征 + 分段系数"的分层模型，但**只有**在留出与影子都比"本段独立模型"更好（D-21 同口径）时才启用，与 D-36 公司偏移的规则一样 |
| 训练数据 | regular：沿用 2021 起；pre/post：已有多年 SIP 延长时段历史，但 04:00–07:00 的参与者结构在 12-06 后会变，加 `regime` 特征，并用 12-06 之后的数据做独立留出；overnight：**12-06 之前没有 SIP 历史**，只有 ATS（Blue Ocean）数据，只能作预训练实验，不能作为上线依据 |
| 夜盘冷启动 | 前 20 个交易日：只发布基线（HAR 波动 + 持续性），只做区间、不显示方向；20–60 个交易日：模型影子运行；满足 D-21 门槛（留出 ≥ 60 个独立交易日 + 影子 ≥ 20 个交易日）后才可进入内部 v1/v2 显示。按 12-06 启动推算，夜盘方向预测**最早约 2027 年 3 月**可以考虑开放 |
| 与 6 个月快速路线的关系 | 夜盘模型的代码与 regular 同时写完（12 月），但"可信"的时钟独立计算，不影响 regular 的 60 个交易日计时 |
| 新特征（fs-0.3） | 段落标识、距段落结束分钟、段内已实现波动、价差/深度/成交量相对本段常态、上一段收益（post → overnight → pre 链条）、跨市场特征（§7）、夜间新闻计数 |

---

## 5. 按时段区分的事件权重（D-53）

同一类新闻在不同段落的价格反应强度、吸收速度不同。新增配置表 `event_session_weights`（版本化 `esw-0.1`）：

| 字段 | 说明 |
|---|---|
| `event_type` × `session_tag` | 例：`earnings` × `post_market` |
| `prior_weight` | 先验影响强度（相对 regular = 1.0） |
| `absorption_half_life_min` | 先验吸收半衰期 |
| `expected_reflected_by_open` | 先验：到次日开盘前已被价格反映的比例 |
| `source` / `fitted_from` | 初值来源（人工先验 / 某次训练） |

初始先验（`proposed`，只作为模型输入特征与界面说明，之后由数据拟合替代）：

| 事件 | 常见发布段落 | 先验 |
|---|---|---|
| 财报（盘后 16:05 前后发布） | post_market | 盘后反应大、价差大；夜盘继续消化；开盘前已反映比例预计提高 |
| 亚洲供应链（台积电月营收、韩国出口数据、日韩半导体股异动） | overnight | **过去只能在 09:30 开盘时一次性体现，现在夜盘就会定价**，这是 23/5 后变化最大的一类 |
| 美国宏观（CPI、就业 08:30） | pre_market | 盘前反应强 |
| 夜间政策、总统讲话、出口管制 | overnight / post_market | 流动性薄，过度反应与反转概率高 |
| 盘中公告 | regular | 原有模型 |

衡量指标：**价格发现比例** = 某段落收益 / 收盘到次日开盘的总收益（按事件类型统计）。这是验证"夜盘是否真的提前定价"的直接证据，也决定 `to_next_open` 模型应该多相信夜盘价格。

所有权重只通过 MP §7.1 的受控训练闭环更新，不在线上直接改。

---

## 6. 流动性、价差与深度风险（D-54）

新增每分钟流动性快照 `liquidity_snapshots_1m`：

| 字段 | 说明 |
|---|---|
| `spread_bp_median` / `spread_bp_p90` | 本分钟 NBBO 价差 |
| `top_of_book_size_usd` | 买一/卖一挂单金额（一档；有 L2 数据时加 `depth_10bp_usd`，否则为空并注明原因） |
| `volume` / `trade_count` / `quote_updates` | |
| `liquidity_score` | 以上各项相对"同段同分钟桶近 20 日中位"的综合分 |
| `liquidity_state` | `green` / `yellow` / `red` |
| `move_on_thin_volume` | 1 分钟内价格变动 > 2σ 但成交额低于段中位 20% → `true`（"低量异动"，提示可能是流动性造成的假信号） |

使用规则：
- `red` → 方向预测弃预测（`thin_liquidity`），只发布区间；区间宽度至少包含当前半价差。
- 预测结果页显示"当前价差 / 本段常态价差"，夜盘统一提示"夜盘流动性较低，价格可能被少量成交推动"。
- 结算时若起点或终点处于 `red` → 结算有效但单独分组统计，避免低流动性样本污染模型评价。
- 与下行风险监测中心（`DOWNSIDE_RISK_WARNING_CN.md` §3A）对接：夜盘急跌、价格触及夜盘价格带、低量异动、夜盘停牌，全部作为"事实型监测"事件推送，不受模型门槛限制。夜盘急跌在流动性红色时标"可能是流动性造成"。

---

## 7. 跨市场联动（D-56）

### 7.1 时间对照（12 月为美东标准时间 EST；夏令时下各提前 1 小时对应）

| 市场 | 本地交易时间 | 对应 ET（EST） | 落在美股的段落 |
|---|---|---|---|
| 日本（东京） | 09:00–15:30 JST | 19:00–01:30 | post 末尾 → overnight |
| 韩国（KOSPI：三星、SK 海力士） | 09:00–15:30 KST | 19:00–01:30 | 同上 |
| 台湾（台积电 2330） | 09:00–13:30 | 20:00–00:30 | break → overnight |
| 香港 | 09:30–16:00 | 20:30–03:00 | overnight |
| 欧洲（ASML、BE Semi，STOXX） | 08:00–17:30 CET | 02:00–11:30 | overnight 末尾 → pre → regular 前 2 小时 |

**结论**：美股夜盘正好覆盖亚洲整个交易日和欧洲开盘。这正是夜盘价格会对亚洲半导体走势做出反应的原因，也是跨市场特征最有价值的地方。

### 7.2 低成本做法

1. **优先用在美国夜盘交易的美国上市代理品种**：TSM（台积电 ADR）、ASML（ADR）、EWJ（日本）、EWY（韩国）、EWT（台湾）、FXI/KWEB、以及 SMH/SOXX。它们 12-06 起也在 SIP 夜盘中，和个股用**同一个行情源、同一时钟**，不额外花钱，时间对齐最干净。
2. **本地市场数据作补充**：日经、KOSPI、加权指数、三星/海力士/台积电本地价格，只取延迟或收盘数据（免费源），用于事后归因与训练特征，不用于实时发布；在接入付费源前不做实时特征。
3. **宏观与汇率**：USDJPY、USDKRW、USDTWD（免费延迟数据即可）。
4. **股指期货**（ES/NQ）：CME 数据收费，暂不接入；夜盘 QQQ/SPY 已能覆盖大部分信息。
5. **亚洲事件日历**：台积电月营收（MOPS，每月 10 日前）、韩国出口数据（每月 1 日 09:00 KST，前 10/20 日初值）、日本央行会议——全部进入事件库，并标注它们落在美股哪个段落。

### 7.3 契约

跨市场品种复用 `securities`（`coverage_tier = 'reference'`，新增字段 `home_market`、`home_tz`、`home_session_calendar`），时间对齐沿用 `available_at` 规则（延迟数据的 `available_at` = 实际可得时间，不得用交易所时间代替，回放中防止"偷看"）。

---

## 8. 预测与实际对照、评分分组（D-57）

- `forecast_vs_actual`、`forecast_accuracy_rollups` 增加分组键：`session:regular`、`session:overnight`、`session:pre_market`、`session:post_market`、`benchmark_mode:*`、`liquidity:red`。
- 股票页"预测对照"图以交易日为横轴单位（21:00 → 次日 20:00），背景按段落着色，break 段留空。
- 准确率卡片**按段落分开显示**，夜盘在 n < 30 时只显示计数（"样本不足"）。
- 研究页新增"价格发现分解"：每个交易日 收盘→开盘 的变动分成 post / overnight / pre 三段，和当时的事件放在一起。

---

## 9. 券商可交易窗口（D-59，仅显示）

系统本身不下单，但你和团队用 Fidelity。新增配置表 `broker_access_windows`：

| broker | 生效 | 可交易时间（ET） | 状态 |
|---|---|---|---|
| fidelity | 现在 – 2026-12-31 | 07:00–20:00（盘前 07:00–09:28） | 官方已证实 |
| fidelity | 2027Q1（具体日待定） | 04:00–20:00 | 官方 X 回复证实 |
| fidelity | 2027 夏季前 | 每日约 22 小时 | 二手报道，`to_verify` |
| fidelity | 2027 夏季后 | 23 小时 | 二手报道，`to_verify` |

预测卡片显示"当前 Fidelity 账户可否交易"（例：凌晨 02:30 的夜盘预测标"仅供观察，Fidelity 当前不可交易"）。公司账户是否同步开通未确认，配置中单列 `account_type = corporate`，默认按"不可交易"显示直到确认。
路线图 Phase 7（自有资金交易，`ROADMAP_EXTENSIONS_CN.md`）的任何下单逻辑必须同时读此表；夜盘只允许限价单。

---

## 10. 数据成本影响（D-58）

| 供应商 / 方案 | 夜盘覆盖（2026-12-03 查询） | 额外费用 | 对本项目 |
|---|---|---|---|
| **Massive（原 Polygon）** | 官方博客：12-06 首个夜盘起，REST、WebSocket、Flat Files **所有方案都包含夜盘**；日线 VWAP 只算 regular，日成交量含 23 小时；交易日 21:00 切换 | **无** | Starter $29（15 分钟延迟）足够做夜盘研究存档；实时需 Advanced $199 |
| **Alpaca Algo Trader Plus $99**（当前 T1 推荐） | 公告页：交易所上线后 SIP 延伸到 21:00–04:00；但"NMS 夜盘与 ATS 数据仍为独立数据流，暂无合并数据流"；合并的 24/5 历史 K 线"计划中、无日期"。Blue Ocean（BOATS）夜盘数据是**另外收费**的数据流（需联系销售），现有方案页未列出 | SIP 部分预计无；BOATS 另计 | **需在 12-07 夜实测**：WebSocket 是否推送 21:00–03:55 SIP 报价、历史接口能否取到夜盘 1 分钟 K 线 |
| **Databento**（按量） | SIP 与全部 NMS 交易所、ATS 都覆盖夜盘；另有 Blue Ocean 全量订单簿，**历史可回溯到 2025-08**（含 20:00–21:00 break） | 按 GB 计费，价格未公布具体数 | 唯一能买到 12-06 之前夜盘历史的低成本途径，可作夜盘预训练实验（用 $125 注册额度先试） |
| Alpaca Basic / IEX 免费 | IEX 不在首批夜盘交易所名单中 | — | 免费方案**拿不到**夜盘实时数据 |

**建议（proposed）**：
1. 继续 T1（Alpaca $99）作为实时主源，**12-07（周一）夜**实测夜盘 SIP；若实时或历史拿不到夜盘，实时主源换为 **Massive Advanced $199**（T1 月成本从约 $128–158 升到约 $228–258），Alpaca 留作备份或停订。
2. **从 12-06 21:00 第一晚起就存档**夜盘数据（即使模型还没写好）。夜盘历史买不到同口径的，晚一天开始就少一天样本。做法：若 Alpaca $99 实测可取夜盘 SIP 报价，就用它存档 NBBO 报价 + 1 分钟 K 线；在此之前，最便宜的兜底是 Massive Starter $29 每天下载前一交易日的 1 分钟 / 秒级 K 线 Flat Files（15 分钟延迟不影响存档；但 Starter 不含报价，结算需要的 NBBO 报价存档仍要靠 Alpaca $99 或 Massive Advanced）。
3. 12-06 之前的夜盘历史（Blue Ocean）只买 4 只首批 + SMH/QQQ 的 1 分钟数据，用 Databento 注册额度，不超过 $125 前不额外付费。
4. 所有方案仍为个人 / 内部使用授权，符合"仅内部团队使用"的定位。

详见 `business/DATA_COST_COMPARISON.md` §2.6（0.3 版新增）。

---

## 11. 启动风险与核对清单（D-60）

- **启动可能推迟**：每天检查 Nasdaq 23/5 信息页与 SIP 公告；`regime_effective_from` 只改配置。
- **第一周数据标定**（12-07 至 12-11）：用实际数据重新标定 §2.3 的价差/年龄/同步参数，产出 `docs/overnight_week1_report.md`（每只股票每段：合格报价率、同步成功率、价差分布、成交额、无报价分钟数）。
- **时区与夏令时**：2027-03-14 美国进入夏令时，亚洲不调，§7.1 的对应关系会整体平移 1 小时；欧洲 03-28 才切换，中间两周对应关系特殊。日历测试必须覆盖这两段。
- **监管细节待核**（`to_verify`）：夜盘价格带参考价时间（来源说法有 19:30 与 19:45 两种）、半日市当天盘后与夜盘安排、公司行为停牌（除权前一日 20:00–21:00 强制停牌，08:00 复牌）。
- **不变的东西**：官方收盘价、`regular_60m` 等现有目标、regular 的 60 个交易日上线计时。

---

## 12. 决策汇总（写入 MP §9，状态均为 `proposed`，除注明外）

| ID | 主题 | 摘要 |
|---|---|---|
| D-49 | 时段模型与交易日 | 7 个 `session_tag`；交易日 21:00 ET 切换；`regime_effective_from` 可配置；`cal-0.2` |
| D-50 | 23/5 采集 | 全段采集，`session_tag`/`trade_date`/`venue_scope`/`is_form_t`；训练与结算只用 `sip_nms`；`qr-0.2` 分段合格报价 |
| D-51 | 目标与结算 | 现有目标不变；`next_regular_session` 锁定 `target_trade_date`；新增 `rolling_60m(_move)`、`to_next_open`，正式定义 `overnight_gap`；窗口不跨段落边界；延长时段用 NBBO 中间价；`benchmark_mode` 三档 |
| D-52 | 分时段模型 | `session_scope` 强制匹配；`sigma-0.2` 分段；分段阈值与校准；夜盘冷启动（基线 → 影子 → 门槛） |
| D-53 | 时段事件权重 | `event_session_weights`（`esw-0.1`）；价格发现比例指标 |
| D-54 | 流动性风险 | `liquidity_snapshots_1m`、三色状态、低量异动；红色弃方向预测 |
| D-55 | 时刻表 `sched-0.2` | regular 不变；post/overnight/pre 每小时槽位，各段单独主评分；内部每 5 分钟滚动 60 分钟曲线 |
| D-56 | 跨市场联动 | 优先美国上市代理品种（TSM、ASML、EWJ、EWY、EWT）；本地市场仅延迟数据；期货暂不接 |
| D-57 | 对照与评分分组 | 按段落、基准模式、流动性分组；价格发现分解视图 |
| D-58 | 数据成本 | 12-07 实测 Alpaca 夜盘；不行则换 Massive Advanced；从第一晚开始存档 |
| D-59 | 券商可交易窗口 | `broker_access_windows`（Fidelity 分阶段）；仅显示，Phase 7 必须遵守 |
| D-60 | 启动风险与第一周标定 | 推迟只改配置；第一周报告重定参数；`to_verify` 清单 |

---

## 来源

- Nasdaq 23/5 Trading Information Hub：https://www.nasdaq.com/23-5-trading
- Databento，《23/5 trading in US equities: What you need to know》（2026-11-16）：https://databento.com/blog/us-equities-overnight-trading
- Alpaca，NMS Exchanges 23/5 Overnight (Dec 6, 2026)：https://docs.alpaca.markets/us/docs/nms-exchanges-235-overnight-dec-6-2026 ；24/5 Trading：https://docs.alpaca.markets/us/docs/245-trading
- Massive，《US equities move to 23/5 trading》（2026-11-30 更新）：https://massive.com/blog/us-equities-move-to-23-5-trading
- WilmerHale，《23x5 Trading Comes to US Exchanges》（2026-09-29）：https://www.wilmerhale.com/en/insights/client-alerts/20260929-23x5-trading-comes-to-us-exchanges-what-firms-should-know-before-launch
- Fidelity 官方 X 回复（第一阶段 2027Q1 盘前 04:00）：https://x.com/Fidelity/status/2127478968202789300
- Yahoo Finance，Fidelity 暂不参与 23 小时交易：https://finance.yahoo.com/markets/stocks/articles/robinhood-launch-weekend-stock-trading-043137132.html
