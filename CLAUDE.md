# CLAUDE.md · baam-stock 项目规则

每次会话都遵守以下规则。

## 项目
- 项目名 **baam-stock**；用途：美股研究与预测（首批 NVDA、AMD、AVGO、MU；第二批 TSM、MRVL；第三批 AAPL、AMZN、TSLA、SPCX，仅日线）：**研究与验证**（Phase 0–5），以及门槛通过后用**自有资金**做**系统执行交易**（Phase 6 买卖信号、Phase 7 执行，规则见下方「交易执行」）。仅限内部团队使用，不对外开放，不对第三方提供信号、建议或代客交易；不构成投资建议。
- 设计文档：`docs/BUILDING_MASTER_PLAN.md`（MP，plan-0.8）、`docs/DATA_CONTRACT.md`（DC，contract-1.7）、`docs/DEVELOPMENT_PHASES.md`（DP，phases-0.8）、`docs/SESSION_23x5_DESIGN_CN.md`（session-0.1，23/5 设计稿；已按 MP §13 只追加并入，未实现部分见 DP「0.8 增量」）、`docs/roadmap/ROADMAP_EXTENSIONS_CN.md`（**roadmap-0.3，当前计划**：6 个月快速路线，Phase 5–7）、`docs/roadmap/DOWNSIDE_RISK_WARNING_CN.md`（risk-0.2，下行风险预警设计稿：未收到专门的开发指令前不实现）。roadmap-0.3 与 MP/DP 中"无交易执行""Phase 5–7 仅规划"等说法冲突时，以 roadmap-0.3 为准。`prototype/` 只作 UI 与字段参考，不修改。

## 技术栈
- Next.js（`apps/web`）+ Supabase（Postgres、Auth、RLS、Realtime）+ Python 3.12（`services/py`，包名 `sr`，uv 管理）；pnpm workspace。

## 规则
- **单一事实来源**：`docs/DATA_CONTRACT.md` 与 `packages/contracts/schemas`。字段名、枚举值必须与 DC 完全一致；改契约时先改 DC 和 JSON Schema，并升 `schema_version`（当前 `contract-1.7`：Phase 5–7 + 影子期单人复核 + 日线影子数据任务 + 23/5 时段 + 第三批 batch3 + 新闻标题；以后的新表继续以只追加的增量加入，不改现有列与枚举含义，每次先经用户同意）。
- **未定事项**一律采用 MP §9 决策表默认值；参数放 `config/*.yaml`，不硬编码；发现矛盾记入 `docs/OPEN_QUESTIONS.md`，不要自行发明语义。
- **时间**：一律存 UTC（`timestamptz`），显示 `America/New_York`；任何涉及时间的函数都要有"读取 as_of 之后的数据即报错"的负向测试。
- **不可覆盖**：预测、分析、结算、数据快照只追加新版本。
- 不接入真实付费 API，不提交任何密钥；需要密钥的适配器只留接口与 `.env.example`。所有示例数据标注 synthetic / 虚构。
- 每个阶段按 DP 的验收用例（AC-xx）写自动化测试；完成定义见 DP「每项任务的完成定义」。改动后更新 `docs/CHANGELOG.md`。
- 窗口长度一律通过 `target_id` 与配置读取，不要写死 60 分钟。

## 交易执行（Phase 6–7，roadmap-0.3）
- **门槛管"开启使用"，不管"编码"**：代码可以提前写完，但每个新功能放在功能开关之后，默认关闭；门槛数值不变。
- **真实下单默认关闭，不写任何自动启用逻辑**（不因门槛达标而自动打开）。开启 7b、7c 或提高额度，须研究员与审核人书面签字后由人手动打开，并写入 `kill_switch_events` / 审计日志；kill switch 触发后的恢复同样只能人工操作。
- **Claude 不得**打开真实下单开关、发送真实订单、提高风控额度或绕过风控与对账；只实现并测试代码与模拟版。
- 交易服务 `services/trader/` 独立部署，使用独立 schema `trading`；只读研究系统发布的信号，不修改任何研究数据。
- 券商经 `BrokerAdapter` 接入：先实现模拟版（paper）；真实券商实现默认关闭。仓库、CI 与开发环境不存放任何券商生产密钥（只留接口与 `.env.example`）。
- 风控在交易服务内强制执行，不依赖研究系统：额度上限、白名单（首批股票与指定 ETF、仅正常交易时段、停牌/LULD 不下单）、数据前提（行情陈旧、质量降级、模型回滚、漂移 → 暂停新开仓）、kill switch（人工 + 自动）、每日对账、全链路不可修改的审计。
- 实时观察期（第 2–4 个月）冻结模型与信号版本，只修 bug、不调参数；改版会让对应时钟重新计时（roadmap §0A.3）。

## 常用命令
```bash
pnpm install                                   # JS 依赖
pnpm -r build                                  # contracts 生成 TS + web 构建
pnpm --filter contracts test                    # examples/*.json 通过 schema 校验
pnpm --filter web test                          # 网页测试（Node 22 内置测试，--experimental-strip-types）
pnpm --filter web test:e2e                      # e2e（Playwright，合成 fixture 数据；先 pnpm -r build）
DATA_SOURCE=fixture pnpm --filter web dev       # 本地看页面（合成数据，无需 Supabase）
uv sync                                        # Python 依赖（根目录 uv 项目，引用 services/py）
TEST_DATABASE_URL=postgresql://… uv run pytest services/py/tests -q   # Python 测试（含数据库测试）
uv run ruff check . && uv run mypy services/py/sr scripts   # CI 同样检查 scripts/
uv run python scripts/make_fixture.py          # 生成合成 fixture（synthetic）
uv run python scripts/validate_sample.py --fixture data/fixtures/nvda_2026-12-01_1s.parquet
supabase start && supabase db reset            # 迁移 + seed（需 Docker）
make check                                     # 以上检查一次跑完
uv run python scripts/check_labels.py --queue 10   # 标注审核：下一批文档；--keys 自检；--text 取原文
uv run sr live --symbols NVDA,AMD,AVGO,MU --dry-run   # 合成行情当作实时流：1 秒层、延迟、异动、计划任务
uv run sr worker --once [--slots]              # 执行到期 jobs（--slots 含时刻表预测；含用户补充核验）；sr schedule <日期> --enqueue sec_nvda,… 排当日任务；uv run sr quality --from … --to … 质量报表
uv run sr train --dataset <ds> --recipe market_event_logit; uv run sr evaluate --candidate <mdl> --comparator <mdl> [--dataset <ds>]; uv run sr dataset-diff <a> <b>   # 训练后台（DP 3.01–3.06）
uv run sr macro-backfill --series CPIAUCSL --from … --to … [--archive DIR]   # ALFRED 首发值回填；uv run sr dockets 轮询法院案卷
uv run sr horizon dataset|train|evaluate|publish|settle --target close_5d …   # 中期预测（DP 5.05–5.08；publish 需 horizon.enabled）
uv run sr daily [日期]                          # 排当日日线影子任务（OQ-88：基本面、Alpaca 日线、SEC 申报日历；中期预测需 horizon.enabled）
uv run sr horizon dividends --from 2018-05-01; uv run sr horizon vix --backfill --from 2018-05-01   # 免费分红（Alpaca）与 VIX（Cboe）回填（OQ-89；日常由 bars_daily 更新）
uv run trader status --account ACCT; uv run trader kill|resume|confirm|reject …   # 交易服务（DP 7.10；TRADER_DATABASE_URL，角色 trader_service；真实下单关闭）
uv run sr signals define-example|backtest|start-paper|paper|submit|approve …   # 买卖信号（DP 6.02–6.08；模拟盘需 paper_enabled）
uv run sr audience <mdl>; uv run sr back-office [--as-of …]; uv run sr compliance; uv run sr recalibrate <mdl>   # 可见层级评估、复盘/漂移/报表、合规（DP 3.10–3.15；再校准只进影子）
uv run sr databento estimate|fetch|build|load-daily|splits …   # D-13 Databento（estimate 免费；fetch 花钱，须 --max-usd 与 --yes 且经用户批准；实时默认关闭）
uv run python scripts/archive_overnight.py [--date D] [--provider fixture]   # 23/5 夜盘与延长时段存档（前一交易日 21:00→20:00 ET；不依赖数据库）
uv run sr live --provider alpaca_iex [--targets NVDA,MU] [--until HH:MM]   # 盘中异动提醒（Alpaca 免费 IEX 实时流，仅提醒；SR_ALPACA_LIVE=1 才开启，OQ-95）
uv run sr news [--since ISO]                   # Alpaca 免费新闻入证据库（覆盖股票；SR_ALPACA_NEWS=1 才开启，OQ-96；服务器每 2 分钟一次）
uv run python scripts/drill.py                 # 运维演练（合成数据、临时库；需 TEST_DATABASE_URL），记录写入 docs/runbooks/drills/
```

## 当前进度
- Phase 0 完成（CI 绿）。**Phase 1 在合成数据上验收通过**（`docs/acceptance/phase1.md`，2026-11-28）；真实数据复验待 D-13 样本（1.01 / 1.02）与 1.18 人工审核 + 付费评估（需批准）。已完成 DP 1.03–1.17、1.19、1.21–1.28（历史类比、证据入库、LLM 接口、事件与版本、财报提取与预期对比、政策事件模板、市场反应与当前解释、证券快照与同水位合并、数据集构建、首次训练与校准、HAR 波动基线与分位数模型、推断与原子发布（契约 contract-0.7.3：`model_versions` 建表）、结算与版本追加、一键运行编排与 `sr run` CLI、日回放与逐条核验报告（`sr replay` / `sr report`）、只读回放网页 `/replay`、运行状态与 display_state 视图、估值背景（只进解释）、场景测试 AC-39～41、公司行为与复权结算、时刻表回放与预测—实际对照（contract-0.7.4）（均为合成数据）、采集记录、推理链与引用校验）。常规默认值由 Claude 自行决定并记入 OPEN_QUESTIONS（用户 2026-11-28 授权），付费调用与真实资金仍需用户批准。1.18：语料 357 份（SEC 291、Federal Register 政策 40、公司新闻稿 26，OQ-41）；全部已有 Claude（extract-0.3）草稿、核对规则 earnings-0.5（OQ-39、OQ-42）、审核指南 `docs/labeling/extraction-v0.md` 与 `scripts/check_labels.py` 已就绪，**等待人工审核满 100 份**后跑评估（付费，需批准）；第三方新闻待 D-15 授权。
- **编码顺序（roadmap-0.3 快速路线，2026-11-28 起）**：不再等 D-13，行情相关任务先用合成 fixture（synthetic）实现与测试，供应商样本到后只换 `MarketDataProvider` 实现并重跑验收。
  1. Phase 1：开发项全部完成（合成数据）；1.01 / 1.02 待 D-13 样本，1.18 待审核；真实数据到位后重跑 `docs/acceptance/phase1.md`。
  2. DP Phase 2、Phase 3（合成数据）。Phase 2 已完成 2.01–2.06（实时行情 1 秒层、jobs 队列与 worker、异动规则、实时证据轮询、四家档案与多公司独立影响、质量报表；AC-17、AC-18 在合成实时日上通过；OQ-58～62）；2.07–2.08 + 2.15 完成（市场页面、一键运行、角色与 RLS 迁移 0007、e2e；OQ-63）；2.09–2.10 完成（新公司接入 1–5 阶段、contract-0.7.5 审计表、AC-32；OQ-64）；2.11–2.14 完成（数据源健康与告警、运营页面、部署文件（未实际部署）、运维手册与演练，AC-36；OQ-65）；2.17–2.18 完成（事件结果结算与条件预测，`sr/settle/event_outcome.py`，AC-43～45；OQ-66）；2.19–2.21 完成（宏观首发值、法院案卷与里程碑候选审核、Form 4 与预期修正链，contract-0.7.6，AC-46～48；OQ-67）；2.22–2.23 完成（质量与有效期界面、迁移 0011 视图授权、行业模板 v2 与跨行业政策解读、虚构测试公司，AC-49 P2 部分、AC-50；OQ-68）；2.24–2.25 完成（时刻表实时调度、预热、slot_missed 告警、实时预测—实际与准确率、股票详情"预测与实际"卡片，AC-54；OQ-69）；2.26 完成（股票详情三步条、① 信息采集页、② 分析与推理页与引用跳转，AC-58；OQ-70）；2.27–2.29 完成（用户补充信息提交与核验、继续分析增量补充运行、补充前后对比，contract-0.7.7，AC-59～61；OQ-71）；2.16 完成：**Phase 2 在合成数据上验收通过**（`docs/acceptance/phase2.md`，2026-11-29；真实数据、部署与运营选择待定）。Phase 3 已完成 3.01–3.07（数据快照对比、market_event_logit 与 GBDT 对照、三层参数、配对评估与门槛 gate-0.1、实时影子、审批 / 部署 / 回滚、研发后台 `/admin`，contract-0.7.8，AC-19～22；OQ-72）；3.08–3.09 完成（接入 6–8：训练池 market_sector_only、按新公司计影子天数（迁移 0014）、公司偏移须 D-36 通过、第二人审批后上线并进入监控页；TSM、MRVL 在合成数据上走完，AC-33；batch2 种子改为 inactive；OQ-73）；3.10–3.13 + 3.15 完成（可见层级与切片、邀请制账号、复盘队列、漂移与只进影子的再校准、研发后台预测对照、合规检查与审计，contract-0.7.9，迁移 0015，AC-31、AC-55；OQ-74）；3.14 完成：**Phase 3 在合成数据上验收通过**（`docs/acceptance/phase3.md`，2026-11-30；真实数据、D-21 / D-33 确认与部署待定）。
  3. **contract-1.0 与 Phase 5 完成（编码，合成数据）**：`close_1d` / `close_5d` / `close_20d`、日线与时点基本面、`sr/horizon/`、门槛 horizon-0.1、16:30 槽位（`config/horizon.yaml enabled` 默认关闭）；迁移 0016；AC-62～AC-68（`docs/acceptance/phase5.md`，2026-11-30；OQ-75）。开启使用仍按 roadmap §1.2。
  4. **contract-1.1 与 Phase 6 完成（编码，合成数据）**：信号定义六要素与版本、成本模型、滚动前推含成本回测与门槛 signal-0.1、模拟盘（`config/signals.yaml paper_enabled` 默认关闭）、审批流程、`/admin/signals`；迁移 0017；AC-69～AC-76（`docs/acceptance/phase6.md`，2026-11-30；OQ-76）。研究系统内不发送任何订单。下一步：Phase 7 `services/trader/`（`trading` schema、模拟版 `BrokerAdapter`、风控、对账、审计、kill switch；真实下单默认关闭；契约增量需用户同意）。
  5. **contract-1.2 与 Phase 7 完成（编码，模拟券商）**：`services/trader/` 独立包与 `trading` schema、角色 `trader_service`、模拟版 `BrokerAdapter`（真实券商占位构造即报错）、两人签字的模式与额度、7a / 7b / 7c 交易循环、风控与数据前提、kill switch（人工 + 自动，只能由人恢复）、每日对账、审计哈希链、演练、CLI 与运维手册；迁移 0018；AC-77～AC-85（`docs/acceptance/phase7.md`，2026-11-30；OQ-77）。**真实下单默认关闭**，开启须券商选定、法律 / 税务 / 内部授权确认、研究员与审核人书面签字后由人手动操作。
  5b. **contract-1.3 影子期单人复核（用户 2026-12-01 同意，OQ-82，迁移 0019）**：同一人可在提交 ≥ 24 小时后自行批准模型 / 信号定义（`solo_reviews`），以及模拟账户的模式与额度（`trader solo-request` / `solo-confirm`）；如实记录为单人；真实账户、真实下单仍须两个不同的人，真实账户跳过单人批准的信号。
  5c. **contract-1.4 日线影子（用户 2026-12-01 选定"研究工具 + 影子预测、不交易"，OQ-88，迁移 0020）**：Alpaca 免费 SIP 日线（与官方收盘价逐条一致）接续 Databento 日线；`sr daily` 排当日任务（基本面、日线、申报日历；中期预测：用户 2026-12-02 要求打开 `horizon.enabled`，16:30 影子预测已上线）；计时器 `infra/systemd/baam-daily.timer`（2026-12-02 已在服务器启用）。真实数据上没有模型胜过基准，影子只为积累记录；盘中影子须先购买实时行情。分红（Alpaca 免费）与 VIX（Cboe 免费）已接入（OQ-89，2026-12-02）；加 VIX 的 hz-0.3 仍不胜基准，未上服务器。
  5d. **contract-1.5 美股 23/5（用户 2026-12-03 要求并入，OQ-90，迁移 0021）**：时段与交易日（21:00 ET 切日，`sr/calendar/segments.py`、`config/session_23x5.yaml`，`regime_effective_from` 2026-12-06 21:00 ET）、行情行 `trade_date` / `venue_scope` / `is_form_t`、`next_regular_session` 锁定 `target_trade_date`、夜盘存档 `scripts/archive_overnight.py`（Alpaca 免费 SIP，08:00 ET，计时器 `infra/systemd/baam-archive.*`）；AC-86～AC-89。夜盘模型、新目标、qr-0.2 标定等见 DP「0.8 增量」S-05～S-08（未实现）。服务器（0021 与存档计时器）待用户同意。
  5e. **contract-1.6 第三批 AAPL、AMZN、TSLA（用户 2026-12-04 要求，OQ-92，迁移 0023）**：`coverage_tier` 增 `batch3`；同业篮子 `megacap_peer_v1`（AAPL、MSFT、AMZN、GOOGL、META、NVDA、TSLA，剔除目标后等权，QQQ 仅参考）；只做日线影子预测（Alpaca 免费日线，`sr horizon bars` 回填 2018-05 起），不做盘中、不走接入流程；真实数据上照样不胜基准。SPCX（SpaceX，2026-06-12 上市；OQ-94）同日加入，篮子为全部 7 家大盘股，历史自上市日起。
  5f. **contract-1.7 新闻标题上网页（用户 2026-12-04 同意，OQ-97，迁移 0024）**：`source_document_versions.title`（空时可补填一次）与视图 `stock_headlines`；股票页"Recent headlines"卡片。同日：盘中异动提醒（Alpaca 免费 IEX 实时流，OQ-95，`baam-live.timer`）与 Alpaca 免费新闻入证据库（OQ-96，`baam-news.timer` 每 2 分钟）已在服务器启用；D-15 授权新闻仍待定。
  6. **D-13 = Databento（2026-11-30）**：样本通过 D-35（XNAS.BASIC cbbo-1s；`docs/acceptance/d13_databento_sample.md`，OQ-78）；`sr/marketdata/providers/databento.py` 连接完成（MARKETDATA_PROVIDER=databento、日线自 2018-05、拆股须列入 `config/marketdata.yaml`，OQ-79）。KLAC、SOXX 拆股已由用户确认（2026-12-01）；一年 1 秒报价已购（$39.94，D-35 全年通过）。**远程 Supabase 已迁移到 0018（2026-12-01，`infra/deploy.md`）**。待办：分钟历史（已批准 $13.55）入库与真实数据训练；Databento 实时已谢绝（Plus + Nasdaq Basic 约 $3,180/月，用户 2026-12-05 回信谢绝；历史数据继续按量付费；实时候选 Alpaca SIP，OQ-85）。DigitalOcean 服务器 `baam-worker` 已配置（worker 已安装、未启用，`infra/deploy.md`）；券商：Alpaca 模拟盘已接入（`TRADER_BROKER=alpaca_paper`，OQ-81），真实账户须签字后由人开启。分钟成交量条已购（$5.81）。
  - 需要用户并行推进：D-13 行情样本（含历史 NBBO 与 ≥ 10 年日线）、D-15 新闻授权、D-16 共识数据、券商候选与模拟账户、法律 / 税务 / 内部授权确认。
- 数据库测试：设置 `TEST_DATABASE_URL`（管理员连接串，测试会建临时库）后运行 pytest；CI 自带 postgres:17。
