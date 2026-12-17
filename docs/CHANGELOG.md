# CHANGELOG




## PDCA: trader's view and absolute-direction idea — 2026-12-17
- `docs/research/PDCA.md`: scorecard adds the trader's view (main-model calls as buy / sell, judged on the stock's own
  move vs "always up", return per call after cost-0.1 vs holding; shown on the accuracy dashboard). Backlog idea A:
  forecast the stock's own up / flat / down, pass rule pre-registered; a live target needs a contract change (user OK).

## Research documents on the site — 2026-12-15
- `/admin/research` (researcher+): lists `docs/research` documents and renders them from their Markdown, bundled at build
  time (`next.config.mjs` asset/source; `lib/markdown.ts`, no HTML from the document is injected). First documents: the
  2027 AI outlook (with an independent review, section 15) and the PDCA plan. Unit tests check every table in them parses;
  e2e `research.spec.ts`. Note: the repository is public, so these documents are public on GitHub (user's choice).

## Forecast improvement loop (PDCA) and Cycle 1 — 2026-12-15 (OQ-114)
- `docs/research/PDCA.md`: weekly pre-registered experiments, daily checks, monthly decisions; backlog and graveyard.
- Cycle 1 research scripts (read-only on the database): `scripts/flat_from_range_pilot.py` (passes 1d / 20d),
  `scripts/news_tone_pilot.py` (Claude headline tone, $3.65, no gain), `scripts/close_curve_gap_pilot.py` (closing
  curve → next open, no gain).
- fr-0.1, flat from the move range (shadow only): `sr horizon train --features hz-0.2 --move-model --flat-from-range`
  stores the calibration-split |y / scale| quantile grid (`flat_model` in the artifact, `hyperparams.flat_model`); the
  forecast sets P(flat) = P(|y| <= band) from the mv-0.1 scale, out / under keep the model's ratio, abstains when a
  move input is missing. `primary_model()` never picks such a model and `_one` refuses one outside shadow.
  `config/horizon.yaml flat_model`. No contract change.

## Main 5-day model switched to Platt calibration — 2026-12-14 (OQ-113)
- Production: the close_5d main model is now a Platt-calibrated hz-0.2 model (2016 history, `…EXKWH3`), so each stock gets its own 5-day probabilities; the isotonic model continues as a shadow. First Platt 5-day forecasts at 16:30 ET on 2026-12-15. No code change.

## Accuracy export: model names from the database — 2026-12-14
- `scripts/accuracy_export.py` names each model from its own record (calibration, move model, history start, end of its id), e.g. "Platt · 2016+ data · …B3K761", instead of a hard-coded prefix table that said "Main" / "Shadow" (roles change; the role stays its own column). New versions get a name without editing the script.

## Main daily models switched to Platt calibration — 2026-12-09 (OQ-113)
- Production: close_1d and close_20d main models are now Platt-calibrated hz-0.2 models (2016 history); the isotonic models that clamped MU "flat" and NVDA 20-day "outperform" at 1 % continue as shadows. close_5d unchanged. No code change.

## News-as-input study — 2026-12-09 (OQ-112)
- `scripts/news_direction_pilot.py` (research, read-only, no LLM): news volume and news-vs-quiet day moves as inputs to the close_1d / close_5d forecasts on the 7 months of free Alpaca news. No difference; nothing added to the models. Headline-content scoring (paid) not run.

## Overnight-move study — 2026-12-08 (OQ-111)
- `scripts/overnight_pilot.py` (research, read-only): close → next open move vs basket (the overnight session's proxy with history) as inputs to the close_1d forecast, split-day (usable at 16:30) and next-open (pre-open update, upper bound) variants against hz-0.2. No difference on 2024–2026 out-of-sample data; nothing added to the models.

## Accuracy page: class-frequency baseline — 2026-12-08 (OQ-110)
- `/admin/accuracy` now sets the main model and every shadow against its run's class-frequency baseline on the same settled forecasts: takeaway sentence, KPI cards, a "Main model against the baseline" table per horizon (share right, Brier, difference, 95% day-block range, verdict once 30 settled), baseline columns in the model and stock tables, and a thin dashed baseline line per horizon on both trend charts.
- `lib/accuracy.ts`: `brierOf`, `topClass`, `vsBaseline`, `baselineByHorizon`, `dayBlockCI` (seeded); `AccuracyRow.baseline_probs`; `DataSource.accuracyRows` reads `prediction_runs.baseline_model_version_id` → `model_versions.hyperparams.class_frequency` (no schema change).
- Tests: baseline pairing, verdict rule, fixed-seed range, and a mirror check of `config/eval_fva.yaml min_settled_for_metrics`; e2e checks the baseline table, "too few" verdict and the baseline chart line (synthetic fixture).

## Daily forecast accuracy page — 2026-12-08 (OQ-109)
- `apps/web/app/admin/accuracy/page.tsx` (Research admin → Daily accuracy): main model share right and Brier vs guessing, running totals per horizon (`components/AccuracyTrend.tsx`), every model version incl. shadows, main model by stock, move-range coverage, settled forecasts and what settles next; read live from the database, researcher+ only.
- `lib/accuracy.ts` (pure scoring, as-of filter), `lib/accuracy-rows.ts`, `DataSource.accuracyRows` (Supabase: paged past the 1,000-row cap, settlements in id chunks; fixture: `lib/data/fixture-accuracy.ts`, synthetic).
- Tests: `lib/accuracy.test.ts` (incl. the negative as-of test), `e2e/accuracy.spec.ts` (desktop + mobile; closed to viewers).
- `scripts/accuracy_export.py`: read-only JSON export of the same rows (used by the interim claude.ai page).
- `scripts/options_pilot.py`: pricing and download 8 requests at a time, retries on Databento 5xx, `.partial` files, type fixes.
- OQ-108 resolved: NVDA options 2016–2025 (~$23) show no gain from implied volatility on basket-relative move ranges; no 8-stock purchase.
## Nightly production database backup and restore drill — 2026-12-07 (OQ-107)
- `scripts/backup_db.sh`: `PG_BIN` (pg_dump 17 for the 17.12 production server), `BACKUP_KEEP_DAYS`, the dump is renamed from `.partial` only after `pg_restore --list` passes, portable SHA-256.
- `infra/systemd/baam-backup.service` / `.timer` (02:15 ET nightly). `sr/ops/weekly.py backup_freshness`: the 08:00 ET freshness check opens `source_down` ref `backup:db` when the newest finished dump in `$SR_BACKUP_DIR` is older than `ops.yaml backup.max_age_hours` (30); the weekly mail lists the latest dump.
- First restore drill on a real backup (`docs/runbooks/drills/2026-12-07-backup-restore.md`): every table matched production; runbook notes for restoring into plain Postgres.
- Tests: finished dumps only, a dump stamped after the check time is never counted, the alert opens and resolves.
## Stock page: expected-move card (mv-0.1 shadow ranges) — 2026-12-07 (OQ-106)
- `apps/web/components/MoveRangeCard.tsx`, `lib/moverange.ts`, `DataSource.moveRanges`: per daily horizon the newest move model's latest shadow range (p10–p90, p50) vs the peer basket, the sigma-h reference range, and settled outcomes inside / outside; researcher+ only, labelled research shadow, separate from the forecast-vs-actual card. No contract change.
- Tests: `lib/moverange.test.ts` (newest model per target, coverage on settled rows, nothing published after now) and `e2e/moverange.spec.ts` (synthetic 虚构 NVDA rows; hidden from viewers; empty state).
## Local research database rebuild script — 2026-12-06
- `scripts/realdata_rebuild.sh`: rebuilds the local `realdata` research database from free sources (Databento files on disk, Alpaca daily bars and dividends, Cboe VIX, SEC fundamentals, filing calendar on disk) and the pooled 2016 datasets; refuses any host but 127.0.0.1 / localhost and reads only the Alpaca keys and the SEC User-Agent from `.env.local`. The local cluster now lives outside the session scratchpad.
## Weekly report, freshness alerts, FINRA short volume, news and large-move tests, 2016 history — 2026-12-05 (OQ-101…105)
- `sr/ops/weekly.py`: daily-data freshness (bars, VIX, 16:30 forecasts; `source_down` alerts opened / resolved, run by `sr daily`) and `sr weekly-report [--send]` (freshness, direction, intervals, shadow vs primary); systemd `baam-weekly.service` / `.timer` (Mon 08:30 ET). Config `ops.yaml freshness`, `weekly`.
- `sr/marketdata/providers/finra.py` + `sr finra sync`: FINRA Reg SHO daily short volume (facility files summed; research cache `data/finra/short_volume.parquet`); `short_volume_features` (point in time: a file counts from 18:00 ET). `scripts/finra_short_experiment.py`: no gain → not used.
- `scripts/news_attention_experiment.py`: news activity (Alpaca free history from 2026-04-29) adds nothing to the move-size model yet.
- `scripts/horizon_movesize_experiment.py` part D: large-move probability; evidence too weak → no new target (contract unchanged). User (2026-12-06): revisit after the shadow period.
- 2016-01-04 → 2018-04-30 daily bars from Alpaca (production and local) and VIX from 2016 (local); the move-size model gains at 20 sessions.
- Tests: freshness (incl. a bar not yet available), weekly report text and send, FINRA facility sum / skip / cache / posting time, short features use only files posted before the forecast (synthetic 虚构).

## Daily horizons: mv-0.1 move-size model in shadow — 2026-12-05 (OQ-100)
- `sr/horizon/move.py`: log-variance move-size model (sigma-h, 20-day volatilities, VIX, expected earnings window, earnings timing); `sr horizon train --move-model` fits it into the artifact (config `horizon.yaml move_model`).
- Forecasts of such a model carry an interval from mv-0.1 (every target) with the sigma-h interval stored beside it as `reference`; no interval when an input is missing. sigma-h-0.1 still sets the flat threshold; the primary forecasts are unchanged.
- Training metrics: holdout pinball loss and coverage for `interval:mv-0.1` and `interval:sigma_h`. `sr horizon scorecard` gains `intervals` (pinball, coverage, move model vs its sigma-h reference with a CI from 30 settled).
- Test: synthetic (虚构) train → shadow → publish → settle → scorecard; missing filing calendar refuses; a missing input gives no interval.

## Daily horizons: move-size experiment and expected earnings window — 2026-12-05 (OQ-99)
- `sr/horizon/features.py`: `releases_known`, `expected_release`, `expected_earnings_features` — point-in-time guess of the next own earnings release (year-ago quarter + 364 d) and whether it falls in the forecast window; config `horizon.yaml expected_earnings`. Research input only (no feature set, no production change).
- `scripts/horizon_movesize_experiment.py` (research only, nothing registered): move-size quantile forecasts (static, live sigma-h, log-variance with VIX and earnings) and direction by earnings window, on the holdout. Real data: the live move-size method beats the naive baseline at 1d and 5d; the earnings / VIX model adds 0.4–3 %; direction is not worse in earnings windows, so no abstain rule.
- Test: expected earnings window uses only releases known by the 16:30 forecast (synthetic 虚构), including the negative case of a release known after it.

## Databento live declined; data-vendor emails — 2026-12-05 (OQ-85)
- Databento live (Plus plan $1,500 + Nasdaq Basic licence ~$1,680 = ~$3,180/month, DSA + service order) declined by the user; Databento stays pay-as-you-go for history (no Standard plan). `databento.live.enabled` stays false.
- Live candidate stays Alpaca SIP (Algo Trader Plus $99/month): approved pending Alpaca's written confirmation of internal company use. Earnings estimates (EODHD preferred, FMP alternative): quote requests sent. Nothing bought yet.
- Docs only: CLAUDE.md, OQ-78 / OQ-79 / OQ-85, `infra/deploy.md`, `config/marketdata.yaml` comment.

## Daily horizons: calibration experiment, Platt for new models, live scorecard — 2026-12-05 (OQ-98)
- `scripts/horizon_calibration_experiment.py` (research only, nothing registered): calibration method × training pool × C on one pooled dataset per target, chosen on validation, reported on the 2-year holdout. Real-data result: no variant beats class_frequency; the best blend weight toward the model is 0; the live isotonic setup is significantly worse at close_1d, and pooled + Platt removes the identical-probability steps and 1 % extremes.
- `config/horizon.yaml model.calibration: platt` for horizon models trained from now on (existing artifacts keep their calibrator; `isotonic` still selectable, anything else refuses).
- `sr horizon scorecard`: settled horizon forecasts per target × model (primary and shadow) and per security, Brier next to the run's class_frequency baseline, paired difference with a session-block CI from 30 settled; shadow vs primary pairs. Read only.
- `horizon_settle` refreshes `forecast_accuracy_rollups`; rollups now include close_1d / close_5d / close_20d (BSS vs class_frequency from 30 settled, counts before).
- Tests: calibrator follows the config, scorecard and rollups after a synthetic (虚构) settlement.

## Headlines on the stock page — contract-1.7 — 2026-12-04 (OQ-97)
- Contract-1.7 (migration 0024, user-approved): `source_document_versions.title` (the title as received; may be filled once while empty, never changed; every other column stays append-only) and the view `stock_headlines` (security_invoker: newest version of each `kind = news` document × the securities of its subject companies).
- Ingest stores `title` for every source; `sr news --backfill-titles` fills rows ingested before the column from their stored text.
- Stock page: "Recent headlines" card (newest 10, published / received in ET, linked to the article; researcher access via RLS). Fixture: synthetic headlines, one after the fixture clock (never shown).
- Tests: title stored, view rows per security, fill-once guard, e2e card (synthetic 虚构).

## Free Alpaca news as evidence + headlines in move alerts — 2026-12-04 (OQ-96)
- `sr/evidence/sources/alpaca_news.py`: Alpaca's free news API (fiscal.ai headlines + summaries, real time, history from 2026-04-29) → evidence ingest for items tagged NVDA, AMD, AVGO, MU, TSM, MRVL, AAPL, AMZN, TSLA or SPCX (`subject_company_ids`). `received_at` = this system's first fetch; vendor `created_at` is `source_published_at` (s); a vendor edit becomes a correction version. No analyzer for `news` (the analyze job logs a skip; no LLM call).
- `sr news` (one poll since the last stored item − overlap); systemd `baam-news.service` / `.timer` every 2 minutes. Data source `src_alpaca_news` (kind news, licensed_internal) in the seed. The licensed newswire of D-15 stays undecided.
- Move-alert mails list the ticker's headlines from the last 3 hours (never one after the alert time); a news failure never blocks an alert.
- Off by default (`live_evidence.yaml alpaca_news.enabled: false`; env `SR_ALPACA_NEWS=1`). Tests: covered-ticker filter, paging, first-fetch stamp, off by default, no headline after the alert time, dedupe and corrections on Postgres (synthetic 虚构).

## Intraday move alerts on the free Alpaca IEX stream — 2026-12-04 (OQ-95)
- `sr live --provider alpaca_iex`: Alpaca's free real-time IEX websocket (quotes + halt status) → the existing md-ingest 1-second layer → `MoveScanner` (move_rules-0.1: ≥ 3 % in 15 min, ≥ 2 pp vs the peer basket) for NVDA, AMD, AVGO, MU, TSM, MRVL, AAPL, AMZN, TSLA, SPCX and their basket peers (20 quote symbols + 10 status = the free plan's 30).
- Alert only: hits go to the ops notifier (capped 30 per day) and `data/live_iex/moves/<date>.jsonl`; no database row, snapshot, forecast or order. IEX quotes are qualified with the alert-only profile qr-iex-alert-0.1 (spread ≤ 150 bp, age ≤ 120 s); a failing quote's mid never counts. qr-0.1 and D-05 are unchanged.
- Off by default (`marketdata.yaml alpaca.live.enabled: false`; env `SR_ALPACA_LIVE=1`). systemd `baam-live.service` / `.timer` (Mon–Fri 09:00 ET; exits at the close).
- Tests: message parsing, halt / LULD state, subscription budget, off by default, a synthetic drop fires both rules once per cooldown, a thin book never fires, and ticks received after now are never seen (synthetic 虚构).

## SpaceX (SPCX) joins batch3 — 2026-12-04 (OQ-94)
- SPCX (listed 2026-06-12) gets daily shadow forecasts against all seven mega-caps (`megacap_peer_v1.extra_targets`; basket `bm_megacap_peer_ex_spcx`); the AAPL / AMZN / TSLA baskets are unchanged.
- The ticker identifier is valid from the listing (`universe.yaml listed`): the symbol was a SPAC ETF until 2026-04-07. History loaded from 2026-06-12 (Alpaca, 121 sessions).
- Daily jobs fetch SPCX bars and publish its 16:30 forecasts. Its short history puts the model outside its training range: forecasts are extrapolations.
- No contract or migration change (seed only).

## Relative-volume features for the intraday models (vlf-0.1) — 2026-12-04 (OQ-93)
- `sr databento volume`: the owned ohlcv-1m bars (XNAS.ITCH 2023-11-27 → 2024-06, XNAS.BASIC 2024-07 → 2026-11-25) → `cache/volume_1m.parquet` (regular-session bars by END time, split-adjusted; 4.97 M bars, 17 symbols, 753 sessions). Training only.
- vlf-0.1 (`sr/features/volume_feats.py`): vol_rel_5m / 30m / session-to-date vs the median of the same time of day over the prior 20 sessions of the same source, and vol_rel_30m vs the basket peers; recipes `volume_logit`, `gbdt_volume`. Sessions after the cache refuse (no live volume source).
- Tests: lookahead refusal, later bars never change a row, vectorised = reference, sources kept apart, split adjustment, refusal past the cache (synthetic 虚构).
- Result (local DB, ds re-split to 2023-12-11 → 2026-11-25; holdout 2026-08-13 → 11-25, 74 sessions, 18,420 rows): volume_logit Brier 0.6420 vs class_frequency 0.6444 (diff CI −0.0043 – −0.0004) but the 10:00 slot is worse by 0.0106 → gate-0.1 fails; vs the same model without volume −0.0009 (CI −0.0018 – +0.00001). On validation volume was slightly worse. gbdt_volume no change. No edge; nothing submitted.

## Third batch: Apple, Amazon, Tesla — contract-1.6 — 2026-12-04 (OQ-92)
- Contract-1.6 / migration 0023: `coverage_tier` adds `batch3` (append-only). AAPL, AMZN, TSLA are `batch3`; MSFT, GOOGL, META are `peer_only`.
- New peer basket `megacap_peer_v1` (AAPL, MSFT, AMZN, GOOGL, META, NVDA, TSLA; equal weight without the target; from 2026-12-04) and QQQ reference `bm_qqq_ref`. The seed generator now builds every basket listed in `config/benchmarks.yaml peer_baskets`.
- Each security's basket comes from `securities.primary_benchmark_id`; event peers and the SEC filing calendar follow the basket built for the security's tier.
- `sr horizon bars --securities … --from …`: Alpaca free daily history for securities added later, only for sessions without a stored bar. Splits for AAPL, TSLA, AMZN, GOOGL added to `config/marketdata.yaml`.
- Daily jobs fetch bars for the six new tickers and publish the 16:30 shadow forecasts for AAPL, AMZN, TSLA. Daily only: no intraday forecasts, no onboarding request.
- Real-data check (local): neither the chip-trained nor a batch3-trained hz-0.2 model beats the base rate on the three (OQ-92); the deployment is unchanged.
- Tests: backfill (including a not-yet-settled session), megacap peers, per-security basket lookup.

## Menu and page headings in English only — 2026-12-04
- The small Chinese labels after each top-menu item (监控, 预测, …) and after the page headings (33 pages: market, stock steps, replay, ops, research admin, sign-in) are removed, with their `.zh` style.

## Migration 0022: English alert for a manual onboarding block — 2026-12-03 (OQ-91)
- `block_onboarding` (from 0008) is redefined with the same signature, checks and writes. Its alert now reads "<TICKER> onboarding blocked: <reason>", the same wording as the worker's automatic block. No table, column, enum or contract change; existing alerts keep their text.
- Test: `test_manual_block_alert_is_english` (test_onboarding.py).

## English text in new records — 2026-12-03 (OQ-91)
- Records the system writes are now in English: settlement reasons (60-minute, daily horizons, event outcomes and conditional forecasts), the market-explanation reasoning steps, user-submission steps and verdicts, insider-trade claims, the valuation note, the restricted-material placeholder, health / docket / slot alerts, onboarding blockers and checklist labels, the 7a reminder note.
- Config templates translated: snapshot summaries, reasoning timing notes, exposure channels, cross-industry readings, policy exposure notes, onboarding labels, test-company names. Composed text uses "; " and ASCII parentheses.
- Existing rows are unchanged (append-only). Docstrings, Chinese team documents (drill records, quality report), the bilingual replay report and the contract examples are unchanged; the migration-0008 SQL alert text stays until a later migration.
- Tests updated to the English wording (Chinese test inputs kept).

## Whole-session forecast vs actual (prototype parity 7) — 2026-12-03
- Stock page "Forecast vs actual" card now opens with the whole session:
  - Chart: every relative-return window (10:00, 11:30, 13:00, 14:30 slots and off-schedule runs) on one 09:30–16:00 ET axis, each drawn from its own start. It shows the locked p10–p90 band, the dashed median, the actual path, and settled dots ringed when they land outside p10–p90. Slot markers are drawn, and a "Now" line appears on a live session. Hover and arrow keys read every window at a minute. On phones the chart scrolls sideways.
  - Table: one row per scheduled slot (sched-0.1, including the 08:30 and 16:30 outlooks), one line per target. Columns: status, final p50 [p10, p90], actual (settled value → class, or "so far"), Hit/Miss and inside/outside p10–p90, Brier, and links to the forecast and the replay. A slot with no row reads "Not yet (publishes at …)" on a live session and "No forecast recorded" otherwise.
  - The latest settled and in-progress charts (AC-54) sit side by side below the session view.
  - The accuracy table gains "BSS vs base rate" and a denominators line (published / settled / abstained / could not be settled, last 20 days).
- `lib/session-fva.ts`: pure layout. The slot list mirrors `config/forecast_schedule.yaml`, and a unit test fails if they drift apart. A window that starts after the page clock raises `LookaheadError`; the card then withholds the session view and says why. Off-schedule rows are listed separately.
- Tests: `lib/session-fva.test.ts` (7, including the lookahead negative test), `e2e/fva.spec.ts` (+2). Fixture data synthetic (虚构).

## Replay player (prototype parity 6) — 2026-12-03
- `/replay/[id]`: five-step player (locked inputs → published → start quote → window → settlement) with step links
  (`?step=N`), Previous / Next and ▶ Play; the outcome, status and end quote stay hidden until step 5. Chart: the
  60-minute forecast band and the actual minute path from `forecast_vs_actual` (path from step 4), or the daily
  relative chart for 1/5/20-day forecasts (window and settlement dot revealed by step). Works from the database even
  without an `sr replay` report file; the report's checks are shown when one exists.
- `/replay`: pick from recent locked forecasts, then the report list.
- Data: `fvaRow(predictionId)`; `lib/forecast-chart.ts` shared with the forecast page. FvA chart's last minute label
  no longer clipped. Tests: `e2e/replay.spec.ts` (2).

## Monitor cards (prototype parity 5) — 2026-12-03
- `/`: page subtitle (peer basket semis_peer_v1, SOXX reference only); each card shows market state, last official
  close and its move vs the peer basket with a 30-session total-return sparkline (daily bars), the snapshot move and
  explanation (AC-40 wording kept), explanation and new-catalyst badges, the latest 60-minute and next-day forecast
  (status, call, link), data quality, expiry and refresh; a forecast-status legend.
- `components/Sparkline.tsx`. Tests: `e2e/monitor.spec.ts` (1).

## Event detail page (prototype parity 4) — 2026-12-03
- `/events/[id]`: header with progress / evidence / analysis badges; milestone timeline (clearance ≠ closing note
  kept); related securities linking to their stock pages; event outcome question with its scenarios and a
  "scenarios only" notice when no outcome model is validated; resolution rule (deadline, resolving milestones,
  confirming sources, no-result rule); conditional forecasts with trigger deadline and probability bars; linked stock
  forecasts; per-security analysis with historical analogues (n, period, median, IQR, share positive, fallback level,
  "not enough cases" below 8) and the cross-industry reading; analysis versions table.
- Data: `EventDetail` gains `targets` and `predictions` (Supabase: by event_id). Fixture deal event gains an AMD link
  and two synthetic analysis versions with analogues and impact readings.
- Tests: `e2e/event-detail.spec.ts` (2).

## Stock detail page (prototype parity 3) — 2026-12-03
- `/stock/[ticker]`: header with ticker switcher and peer basket; market card (last official close and its move vs
  the peer basket from daily bars, latest snapshot, data quality); current explanation (observed facts, possible
  drivers, counter-evidence, unexplained, meanwhile, valuation background, link to the reasoning); sector performance
  chart (stock vs peer basket vs SOXX, total return from daily closes; legend, end labels, hover, table view);
  forecast readiness; latest forecast per target; evidence summary with the four timestamps (researcher and above).
- `lib/relative.ts sectorView()`; `components/SectorChart.tsx`; synthetic SOXX fixture bars.
- Tests: `lib/relative.test.ts` (+1), `e2e/stock-detail.spec.ts` (2).

## 23/5 trading sessions (plan-0.8, contract-1.5, migration 0021) — 2026-12-03
- Source: `docs/SESSION_23x5_DESIGN_CN.md` (session-0.1), merged append-only into the current design (MP §13,
  D-49～D-60, DC §3.12, DP「0.8 增量」, AC-86～AC-89; OQ-90) rather than overwriting MP / DC / DP.
- Sessions: `sr/calendar/segments.py` + `config/session_23x5.yaml` — overnight 21:00–03:55, transition, pre, regular,
  post, break 20:00–21:00, closed; trade date switches at 21:00 ET; `regime_effective_from` 2026-12-06 21:00 ET.
- Contract-1.5 / migration 0021: `session_type` += overnight / transition / break; enum `venue_scope`;
  `reference_quotes.trade_date` / `venue_scope` (default sip_nms) / `is_form_t` with backfill; `predictions.target_trade_date`
  (next_regular_session, locked at publication); abstain / invalid / quality-flag values appended.
- `scripts/archive_overnight.py` (no database): previous trade date's 1-minute bars (21:00→20:00 ET) and
  extended-hours NBBO from Alpaca's free SIP history → `data/archive/overnight/<trade_date>/*.<session_tag>.parquet`
  + manifest; timer `infra/systemd/baam-archive.*` (not installed).
- Tests: `test_session_23x5.py`, `test_session_23x5_db.py`, `test_archive_overnight.py`; existing tests unchanged
  except the decisions mirror now lists D-01～D-60.

## Theme and forecast detail page (prototype parity 1–2) — 2026-12-02
- Theme: dark mode (follows the system; a top-bar switch stores light / dark per browser, applied before paint), colour
  tokens for every surface and badge, chart series tokens (prototype palette; dataviz validator passes light and dark,
  light contrast WARN → direct labels and a table view), card grids `.cards.g2/.g3/.g4`, tabs, ticker switcher,
  probability bars, notices.
- Forecast detail `/predictions/[id]`: relative performance vs the locked peer basket from daily closes
  (`lib/relative.ts`, same total-return arithmetic as the mid-horizon settlement), forecast window and p10–p90 at the
  window end, class thresholds, hover and table view; probability bars with the called class marked; threshold note;
  relative range and expected-move cards; settlement box (stock, basket, relative, hit); locked inputs as a list;
  ticker and target tabs; recent forecasts of the same stock and target. Intraday targets get the daily context only.
- Data layer: `dailyBars`, `benchmark` (Supabase, paged; synthetic fixture bars and baskets).
- Tests: `lib/relative.test.ts` (6), `e2e/forecast-detail.spec.ts` (4).

## Web UI in English — 2026-12-02
- All web pages, components, label maps, fixture (synthetic) text and e2e expectations are now English (user request).
  Navigation items and page titles keep the Chinese name as a small secondary label (`.zh`); `<html lang="en">`.
- Field names, enums, data-testids and routes are unchanged. Text written by the Python services or typed by people is
  shown as stored, so some Chinese remains in Supabase mode (explanations, settlement reasons, alert messages).
- e2e `fva.spec.ts` hover test scrolls the chart into view first (longer English text moved it below the fold).

## Dividends and VIX (free sources) — 2026-12-02
- Cash dividends from Alpaca's free corporate actions (`sr/marketdata/providers/alpaca.py`: `dividends()`,
  `apply_dividends()`): on Alpaca's own bars and, as a new bar version, on the stored history (OQ-89). The daily
  total-return index and settlement now count them. Backfill: `sr horizon dividends --from 2018-05-01`.
- VIX from Cboe's free daily file (`sr/marketdata/providers/cboe.py`, source `src_cboe`, seed row): `sec_vix` daily bars,
  refreshed by the `bars_daily` job (no contract change). Backfill: `sr horizon vix --backfill --from 2018-05-01`.
- Feature set hz-0.3 (hz-0.2 + `vix_level`, `vix_chg_5d`; only VIX sessions before D known by 16:30), `sr horizon dataset
  --vix`. On real data VIX does not give the horizon models an edge (OQ-89); the shadow models are unchanged.
- Tests `test_dividends_vix.py` (dividends on new and stored bars, idempotent; VIX availability and negative time tests;
  stale VIX counts as missing).

## horizon.enabled switched on by the user — 2026-12-02
- At the user's explicit request, `config/horizon.yaml enabled: true`: the worker now queues the 16:30 `horizon_publish`
  and `horizon_settle` jobs each session (internal_shadow forecasts for NVDA, AMD, AVGO, MU; candidate models, no
  trading; signals.paper_enabled and real orders unchanged). Tests that check the off path now set the switch off
  explicitly instead of reading the repo default.

## Daily shadow line on free data (contract-1.4) — 2026-12-01
- Alpaca free-plan SIP daily bars (`sr/marketdata/providers/alpaca.py`, `src_alpaca`, OQ-88): closes equal the official
  closes on every bar checked (4,556); point in time (taken 20 min after the close, available from the fetch time);
  appends after the Databento history without rewriting it; unlisted splits refused.
- `sr daily [date]` queues the day's jobs: `fundamentals_sync`, `bars_daily`, `filings_sync` (new job types,
  contract-1.4, migration 0020) and — only with `horizon.enabled` set by a person — `horizon_publish` / `horizon_settle`.
  Timer `infra/systemd/baam-daily.{service,timer}` (installed disabled, like the worker).
- `sr filings sync` and `sr horizon fundamentals` now call `sync_calendar()` / `sync_fundamentals()` (same behaviour;
  the calendar file is replaced atomically).
- Tests `test_daily_data.py` (bars only after the close settles, request window never inside the last 15 minutes,
  split refusal, append-only next to other sources, point-in-time load, job list and flag, worker retry).

## Daily horizons: fundamentals and earnings timing (hz-0.2) — 2026-12-01
- `sr horizon fundamentals`: SEC XBRL companyfacts → fundamental_snapshots (free; append-only, restatements kept).
- hz-0.2 feature set (OQ-87): earnings reaction / sessions since / release tonight / peer releases from the filing
  calendar, point in time at the 16:30 forecast; `sr horizon dataset --filings`, `sr horizon train --features hz-0.2`;
  live forecast of an hz-0.2 model refuses to run without the calendar. Test in `test_filing_events.py`.
- Result (2018–2026, 2-year holdout): close_1d / 5d / 20d, hz-0.1 (now with fundamentals) and hz-0.2 all fail
  horizon-0.1; close_1d and close_5d hz-0.1 are significantly worse than class_frequency. No edge found.

## SEC filing calendar and typed event timing (evf-0.2) — 2026-12-01
- OQ-25 resolved: EDGAR `acceptanceDateTime` is real UTC (checked on NVDA / ADI / AMD / MU earnings 8-Ks);
  `acceptance_datetime_tz: UTC`; synthetic fixtures converted (same instants). The old reading made filings 4–5 h late.
- `sr filings sync|show` (`sr/evidence/filings.py`): EDGAR submissions metadata for the basket names → filing calendar
  (2,417 filings 2017 →; earnings = 8-K item 2.02). Free, public, git-ignored.
- evf-0.2 typed event features (own / peer earnings by trading session, earnings × gap, other filings 24 h),
  recipes `event_typed_logit`, `gbdt_typed`, `--filings` for train / evaluate; evf-0.1 computed with sorted arrays
  (same values, fast on 500k rows); DB event times carry the event category; live inference of evf-0.2 models reads
  the calendar for the security and its peers (fails if missing).
- Result (2018–2026 minute dataset, 215-session holdout): market_event_logit, event_typed_logit, gbdt_typed all fail
  gate-0.1; on event rows a small, not significant improvement (Brier −0.0019, day-bootstrap CI −0.0062 – +0.0022).
- Tests `test_filing_events.py` (categories, UTC parsing, older pages, point in time, peers, live calendar read).

## 1-minute history layer for intraday training — 2026-12-01
- `sr databento build` also writes `cache/quotes_1m/<date>.parquet` from the bought bbo-1m (XNAS.ITCH 2018-05 → 2024-06)
  and cbbo-1m (XNAS.BASIC 2024-07 →): the book at each minute end, split-adjusted (OQ-84).
- `sr dataset --layer quotes_1m` builds intraday datasets from it (t0 = first minute end after the sample time, mids
  keep their minute-end time); recorded as `source_versions.market_data_layer`. Live and settlement unchanged.
- Tests: minute layer, split adjustment, minute provider as_of guard, minute window label (needs a full-minute wait;
  refuses an unfinished window), minute dataset rows.
- `build_rows_chunked` / `sr dataset --workers N`: pieces per security and 250 sessions with a sigma warm-up, in
  processes; same rows as one run (test). 2018-05 → 2026-11, four pilots: 535,581 rows, 2,148 sessions, 83 min on 6.
- Result (scratch DB, holdout 2026-01-21 → 11-25, 215 sessions, 53,493 rows): market_logit Brier 0.6452 vs
  class_frequency 0.6444 (diff CI −0.0006 – 0.0022), hit rate 39.74 % vs 39.73 %; gbdt_direction 0.6452 (CI
  −0.0005 – 0.0021), hit rate 39.2 %. gate-0.1 fails for both: with enough history, fs-0.2 price features show no
  edge over the class frequencies for the 60-minute relative move. Nothing submitted.
- Alpaca SIP quotes pass D-35 on six half-hour windows (97.6 % qualifying, 100 % sync; XNAS.BASIC 98.2 % / 100 %),
  `docs/acceptance/alpaca_sip_check.md`, OQ-85.

## First real-data intraday results — 2026-12-01
- Full-year intraday dataset (XNAS.BASIC 1-second, 2025-11-26 → 2026-11-25, four pilots): 58,788 rows, 246 sessions,
  35 min to build.
- market_logit: validation BSS vs class_frequency +0.0069 (CI 0.0019 – 0.0123), hit rate 42.6 %; holdout (23 sessions)
  Brier 0.641 vs 0.635 (CI −0.006 – 0.022), hit rate 41.5 % vs 39.2 % — gate-0.1 fails (holdout < 60 sessions, Brier CI
  not below 0). gbdt_direction worse than the baseline (validation BSS −0.0078). market_event_logit = market_logit
  (no events loaded in the scratch DB).
- `fit_gbdt_direction` leaves out features with no value on any train row (VIX on Databento data) and records them.

## Calibration floor; first real-data horizon results — 2026-12-01
- `Calibrator` gains a stored `floor` (`prob_floor: 0.01`, OQ-83); older artifacts unchanged. Horizon training hashes the
  calibration settings. Tests `test_calibrate_floor.py`.
- Real daily bars 2018-05 → 2026-11, four pilots (scratch DB): close_1d / 5d / 20d datasets 8,428 / 8,348 / 8,048 rows;
  the market_logit models do not beat class_frequency on the holdout (Brier 0.685 vs 0.656, 0.693 vs 0.660,
  0.665 vs 0.636) — horizon-0.1 fails, so nothing is submitted.

## Dataset build: linear sigma lookup — 2026-12-01
- `build_rows` re-scanned the whole growing history for every row (quadratic: a real year ran 7 h without finishing).
  It now drops windows older than `lookback_sessions` and reuses one sigma per (session, 30-min bucket). Output is
  identical (checked row for row against the previous code on 32 real NVDA sessions: 2,496 rows).

## contract-1.3: solo review for the shadow phase — 2026-12-01
- Migration 0019 (user-approved; OQ-82): `solo_reviews`; `model_approve` / `signal_definition_approve` let the submitter
  approve after 24 h when the gate allows it (`allow_solo_review: true` in gate-0.1, horizon-0.1, signal-0.1, written to
  the gate metadata); `trading.solo_signoff_requests`; the two-person CHECKs on `trading.risk_limits` /
  `trading.mode_changes` became a trigger that also accepts a matured solo request on a paper account without real
  orders.
- Trader: `request_solo` / `confirm_solo`, `trader solo-request` / `solo-confirm`; real accounts skip signals approved
  solo. Paper only; real money still needs two different people.
- DC, JSON Schemas (`solo_reviews`, `trading_solo_signoff_requests`), examples and generated code at contract-1.3.
  Tests: `services/trader/tests/test_solo.py` (4), solo approval of a model and of a signal definition.

## Worker server, Alpaca paper broker, alert fix — 2026-12-01
- DigitalOcean droplet `baam-worker` set up (hardened; code + secrets env; `infra/systemd/baam-worker.service`
  installed disabled; smoke check against Supabase passed). `infra/deploy.md`.
- Alerts: email via Resend failed with Cloudflare 1010 on Python's default user agent; `http_post` now names the
  client. A test alert reached the operator.
- Trader: `trader/alpaca.py` AlpacaPaperBroker (paper endpoint only), `broker_name()` / `make_broker()` (TRADER_BROKER:
  paper | alpaca_paper), whole-share sizing for Alpaca. Tests `services/trader/tests/test_alpaca.py` (9, no network).
  OQ-81. Real orders stay off; no real broker adapter exists.
- Databento: `Request` refuses a mangled symbol list (a comma string split into letters cost $0.55 once); the fetch
  log writes dates as text. Minute trade bars 2023-11 → 2026-11 bought ($5.81, user-approved).

## Real-data intraday datasets — 2026-12-01
- `sr dataset` builds an intraday training dataset from the provider; `sr run` / `sr replay` take `--fixture` or
  MARKETDATA_PROVIDER (databento). Session files are shared across provider instances.
- `config/dataset.yaml basket_history: end_version` (OQ-80): sessions before a basket's first version use the
  build-time basket, recorded in `source_versions`; `strict` refuses. Tests: basket history, CLI provider choice.
- Minute quote history bought (XNAS.BASIC cbbo-1m 2024-07 →, XNAS.ITCH bbo-1m 2018-05 → 2024-06; user-approved). The
  minute trade bars were refused by the account's monthly limit.

## Remote Supabase migrated; alert override — 2026-12-01
- Supabase project brought from 0003 to 0018 (user-approved): backup, rehearsal on a restored copy, then one
  transaction per migration with its history row; seed synced without overwriting; verified identical to a fresh build.
  Log in `infra/deploy.md`.
- `OPS_NOTIFY_CHANNEL` env overrides `config/ops.yaml` notify.channel (the server sets `email`; dev and tests stay `log`).
- KLAC 10:1 (2026-06-12) and SOXX 3:1 (2026-11-05) splits confirmed by the user (ratio from previous close / ex-date
  opening cross); all 17 securities now load (36,268 daily bars from 2018-05).

## D-13 Databento connection (MarketDataProvider + daily bars) — 2026-11-30
- `sr/marketdata/providers/databento.py`: capped fetch (free estimate first; refuses above `--max-usd` or without
  `--yes`), cache build (DBN → 1-second layer, official open / close crosses, consolidated daily bars),
  `DatabentoProvider` (quotes_1s / get_bars / get_official_close with the as_of guard; live `stream_quotes` OFF
  unless `databento.live.enabled`), `DatabentoDailyBars`, `provider()` (MARKETDATA_PROVIDER = fixture | databento).
- `sr databento estimate | fetch | build | load-daily | splits`; `config/marketdata.yaml` md-0.1; data source
  `src_databento` (seed regenerated).
- Real-data checks (scratch DB): 31,956 daily bars for 15 securities from 2018-05-01, reload unchanged; KLAC and
  SOXX refused for unverified jumps; a close_5d dataset and training run on real bars (KLAC diagnostic only).
- Tests `services/py/tests/test_databento.py` (14, no network). OQ-79.
- One year of XNAS.BASIC 1-second quotes bought ($39.94, user-approved). The cache is built per session (streaming,
  incremental; `sr databento build [--force]`), and the provider reads only the sessions a request spans.
  `scripts/databento_validate_days.py` runs D-35 on all 251 sessions: 98.1 % qualifying, 98.6 % sync.

## D-13 Databento sample (DP 1.01, 1.02) — 2026-11-30
- Vendor: Databento (Standard plan). `scripts/databento_inspect.py` (free metadata and cost estimates only),
  `scripts/databento_sample.py` (re-estimates first, refuses above `--max-usd`), `scripts/databento_to_fixture.py`
  (DBN 1-second BBO → the 1-second layer parquet the validator reads). Dependency `databento`; `.env.example`
  gains `DATABENTO_API_KEY=` (the key lives only in `.env.local`).
- Sample (≈ $0.86, user-approved): XNAS.BASIC cbbo-1s passes D-35 (97.8 % qualifying, 99.1 % sync); EQUS.MINI
  fails; official closes from the listing exchanges since 2018-05-01. Report `docs/acceptance/d13_databento_sample.md`. OQ-78.

## contract-1.2 · Phase 7 trader service (DP 7.01–7.10; AC-77–AC-85) — 2026-11-30
- **Contract contract-1.2** (append only), migration `0018_trading.sql`: schema `trading` (broker_accounts, risk_limits,
  mode_changes, reminders, orders, trade_approvals, fills, positions, kill_switch_events, reconciliations,
  audit_events with a SHA-256 hash chain), role `trader_service` (reads published signals, writes only `trading`).
- New package `services/trader/` (`trader`): paper `BrokerAdapter`, a real-broker stub that refuses, signed modes and
  limits, the trading loop (7a reminders / 7b person-confirmed drafts / 7c automatic orders), risk checks and data
  preconditions, kill switch (manual + daily loss / consecutive rejects / disconnect / reconciliation; resumed only
  by a person), daily reconciliation, drill, CLI. Real orders are OFF; no broker credentials anywhere.
- Research side: the paper book also publishes `exit` signals (naming the entry signal) for the trader to read.
- Workspace / Makefile / CI run the trader's mypy and tests. Runbook `docs/runbooks/trader.md`.
- Tests: `services/trader/tests/test_trader.py` (11). Acceptance: `docs/acceptance/phase7.md`. OQ-77.

## contract-1.1 · Phase 6 signals, backtests with costs, paper trading (DP 6.01–6.10; AC-69–AC-76) — 2026-11-30
- **Contract contract-1.1** (append only), migration `0017_signals.sql`: `signal_definitions`, `signals`,
  `backtest_runs`, `backtest_trades`, `paper_orders`, `paper_fills`, `paper_positions`, `signal_performance`;
  `jobs.job_type` + `signal_paper`; lifecycle functions `signal_definition_submit` / `_approve` / `_set_status`
  (researcher submits, a different reviewer approves, audited).
- `sr/signals/` (rules: six elements, decisions and exits; definitions: frozen versions pinned to models; paper:
  the daily book) and `sr/backtest/` (cost model, walk-forward OOS forecasts, engine on official closes, runs + gate).
- Config: `config/signals.yaml` (`paper_enabled: false`, SYNTHETIC example definition), `config/signals/cost-0.1.yaml`,
  `config/gates/signal-0.1.yaml`, `config/jobs.yaml` (`signal_paper`).
- Web: `/admin/signals` (definition, backtest gate and equity, paper clock and deviation, positions, recent signals).
- Tests: `test_signals.py` (8), `e2e/signals.spec.ts`. Acceptance: `docs/acceptance/phase6.md`. OQ-76.

## contract-1.0 · Phase 5 mid-horizon forecasts (DP 5.01–5.10; AC-62–AC-68) — 2026-11-30
- **Contract contract-1.0** (append only; user OK 2026-11-30), migration `0016_horizon.sql`: `target_id` +
  `close_1d`, `close_5d`, `close_20d`; tables `daily_bars`, `fundamental_snapshots`, `valuation_snapshots`;
  `jobs.job_type` + `horizon_publish`, `horizon_settle`. Seed: three `prediction_targets` rows (tdh-0.1), schedule
  `sched-0.2` (sched-0.1 + `s1630_horizon`; sched-0.1 unchanged), data source `src_sec_companyfacts`.
- `sr/horizon/`: bars (synthetic source, append-only ingest with corrections, point-in-time reads, total-return
  index), fundamentals (SEC XBRL companyfacts, point in time, restatements), labels (windows on official closes,
  relative returns, sigma-h), features hz-0.1, dataset (splits, embargo, non-overlapping primary rows), train,
  evaluate + gate `config/gates/horizon-0.1.yaml`, forecast (16:30 slot, shadow), settle (official closes).
- Behind `config/horizon.yaml enabled: false` (default): `sr schedule --enqueue`… `enqueue_horizon` queues nothing,
  the `horizon_publish` job and `sr horizon publish` refuse; nothing turns it on automatically.
- Web: 短线 / 中期 tabs on `/predictions`. DP gains a formal Phase 5 section (5.01–5.10, AC-62–AC-68).
- Tests: `test_horizon.py` (10), `e2e/horizon.spec.ts`. Acceptance: `docs/acceptance/phase5.md`. OQ-75.

## Phase 3 · 3.14 acceptance — 2026-11-30
- **Phase 3 accepted on synthetic data**: `docs/acceptance/phase3.md` (AC-19–AC-22, AC-28 P3, AC-31, AC-33, the
  macro-shock cluster rule, AC-55). No contract change (contract-0.7.9).
- New `services/py/tests/test_phase3_acceptance.py`: AC-21 with a model already live (deployment unchanged), AC-31
  evidence / explanation / scenarios readable at v1 (restricted evidence not), AC-55 recalibration cannot skip shadow.
- Web: a synthetic `regular_60m_move` evaluation in the fixture and an e2e check of coverage + width + "区间过宽"
  (AC-28 P3 page side).

## Phase 3 · 3.10–3.13 + 3.15 staged access, review queue, drift and recalibration, back-office FVA, compliance and audit (AC-31, AC-55) — 2026-11-30
- Contract **contract-0.7.9** (append only), migration `0015_access_review_compliance.sql`: `access_invitations`,
  `access_grants`, `audience_assessments`, `error_review_items`, `error_reviews`, `drift_checks`, `fva_reports`,
  `compliance_runs`, `audit_log`; `predictions.audience_slice`; `alerts.kind` + `compliance`; `jobs.job_type` +
  `fva_daily`, `compliance_check`. Viewer reads of validated forecasts now follow the visibility level (D-33): level
  of the account, the deployment in force at publish time, passing slices from v2; rollups only for unsliced targets.
  `model_approve(…, p_slices)` and `deployment_set_audience` open levels only up to a passing assessment.
  `app_role()` follows the latest access grant (a revoke wins at once).
- Python: `sr/eval/slices.py`, `sr/eval/audience.py` (`sr audience`), `sr/eval/review_queue.py`, `sr/eval/drift.py`,
  `sr/eval/residuals.py` (`sr back-office`), `sr/train/recalibrate.py` (`sr recalibrate`; shadow only; loader and
  evaluation understand recalibrated artifacts, per-slot post-calibration), `sr/ops/compliance.py` (`sr compliance`);
  worker jobs `fva_daily`, `compliance_check` queued by `sr schedule --enqueue`. Forecasts store `audience_slice`.
- Fix found by the compliance check: `restricted_review` evidence is excluded from event features, event analyses,
  the pipeline's event selection and dataset event clustering.
- Config: `config/gates/audience-0.1.yaml`, `config/eval_fva.yaml` fva-0.2 (report, review_queue, drift,
  recalibration), `config/compliance.yaml`, `config/jobs.yaml` (`fva_daily`, `compliance_check`).
- Web: `/admin/fva` (预测对照: grouped accuracy, calibration by slot, residuals, drift, review queue + tags),
  `/admin/access` (可见层级与账号), `/admin/audit` (审计与合规); approve accepts `slices`; `POST /api/access/accept`
  (service role on the server; 503 until configured). e2e `e2e/backoffice.spec.ts`.
- Tests: `test_access_audience.py` (AC-31, invitations, lookahead), `test_back_office.py` (AC-55: report flags s1000,
  drift + alert, recalibration only in shadow, published rows unchanged; review queue), `test_compliance.py`.
  Supplement visibility test opens a level for its viewers. OQ-74.

## Phase 3 · 3.08–3.09 onboarding stages 6–8, TSM and MRVL through to active (AC-33) — 2026-11-29
- No contract change (contract-0.7.8). Migration `0014_onboarding_training.sql`: `shadow_session_count_for(model,
  security)`, `onboarding_security_for_model`; `model_submit_for_approval` also requires the gate's shadow minimum
  for the security an open onboarding request is testing the model for.
- Seed: TSM, MRVL seeded `inactive` (batch2 only after onboarding); `supabase/tests/0001_core_assertions.sql`
  updated to match (CI migrations job).
- `config/onboarding.yaml` onboarding-0.2 (`training`, `shadow`, `activation`); `sr/onboarding/train_stage.py`
  (pool = pilot + batch2 + the new security; dataset; `market_sector` model + `market_sector_company` candidate;
  holdout gate against the live model; both enter shadow) and `sr/onboarding/shadow_stage.py` (shadow sessions of
  the new security; full evaluation; company offset only when D-36 passes, else the candidate is rejected; submit in
  the requester's name; reviewer approval → `active`, coverage tier = target tier). `peer_only` / `reference`
  targets skip the model stages.
- Forecasts of a security that is not covered yet are `internal_shadow` (`sr.forecast.run.security_is_public`).
  `shadow_rows(..., comparator_shadow)` / `evaluate_candidate(..., comparator_in_shadow)` pair two shadow models.
  `deploy.acting_as` restores the caller's role inside an outer transaction.
- Seed: batch2 securities (TSM, MRVL) start `inactive` and enter coverage through onboarding. `sr schedule --enqueue`
  adds securities in onboarding shadow; `shadow_score` re-checks onboarding requests in shadow.
- Web: onboarding detail section ⑥–⑧ (dataset, models, per-company score, shadow progress, company offset,
  approval); fixture flow through training → shadow and a finished MRVL request (SYNTHETIC).
- Tests: `test_onboarding_training.py` (5; AC-33 for TSM and MRVL), e2e onboarding (+1, extended). OQ-73.

## Phase 3 · 3.01–3.07 training back office, comparison, shadow and approvals (AC-19–AC-22); contract-0.7.8 — 2026-11-29
- **contract-0.7.8** (append-only), migration `0013_training_admin.sql`:
  - `model_evaluations` and `model_deployments` become tables; new `model_review_events` and `training_dataset_diffs`;
  - `predictions.shadow_of_prediction_id`, `model_versions.param_summary`;
  - lifecycle functions `model_enter_shadow`, `model_submit_for_approval`, `model_approve`, `model_reject`,
    `deployment_rollback`, `request_training_run`; view `shadow_scored`; researcher+ read policies.
- **3.01** `sr/train/dataset_diff.py` (`sr dataset-diff A B`): added / removed / corrected / filtered / unfiltered counts,
  exclusion reasons, split changes, samples.
- **3.02–3.03** `sr/features/event_feats.py`, `sr/train/models/{market_event,hierarchical}.py`, `sr/train/candidates.py`:
  `market_event_logit`, GBDT direction comparator, market / + sector / + company layers with shrinkage
  (`config/train_candidates.yaml`); `sr train --recipe`.
- **3.04** `sr/eval/{compare,calibration,gate,evaluation}.py`: common coverage, paired differences with day / event-cluster
  block bootstrap, calibration curves, confusion matrices, group breakdown, `interval_width`; gate from
  `config/gates/gate-0.1.yaml`; `sr evaluate`.
- **3.05** `sr/forecast/shadow.py`: shadow forecasts next to every live / replay forecast, scored only after settlement;
  `shadow_score` job once per session.
- **3.06** `sr/train/deploy.py`, `sr model …`: submit / approve (second person) / reject / rollback; post-launch
  `gate_regression` alert (rollback stays manual).
- **3.07** `/admin` pages and `/api/admin/*` routes (DC §6).
- Tests: `test_training_admin.py` (13), `e2e/admin.spec.ts` (8). OQ-72.

## Phase 2 · 2.16 acceptance — 2026-11-29
- `docs/acceptance/phase2.md`: every Phase 2 criterion (AC-17, AC-18, AC-32, AC-34 to AC-36, AC-43 to AC-50, AC-54,
  AC-58 to AC-61) passes on synthetic data. Still needed: real data, deployment and the operations choices listed there.
- New `services/py/tests/test_phase2_acceptance.py` covers the clauses without their own test:
  - AC-34: new evidence gives a new snapshot and forecasts published before t0;
  - AC-35: live single-security p95 ≤ 90 s;
  - AC-61: supplement p95 ≤ 30 s over six runs.
- The Phase 1 on-screen parts are done:
  - AC-40: monitor card check;
  - AC-42: valuation background row (`components/ValuationRow.tsx`) on the ② page and event page, shown only with a
    source and always with its as_of.

  New e2e test `phase1-ui.spec.ts`.

## Phase 2 · 2.27–2.29 user submissions, verification and "继续分析" (AC-59–AC-61); contract-0.7.7 — 2026-11-29
- **contract-0.7.7** (append-only): `data_sources.kind` gains `user_submission` (source `src_user_submission`).
- Migration `0012_user_submissions.sql`:
  - `submit_user_submission()` (idempotent, rate-limited);
  - `request_supplement_run()` (base = the latest finished live run; one per user per security per 2 minutes);
  - `supplement_visible()` and policies keeping supplement results private until their inputs are verified.
- **2.27** `sr/submissions/`:
  - multi-label category suggestions;
  - verification with seven checks: link, MNPI screen, duplicate, domain, origin tracing, content, time;
  - statuses verified_primary / media_level / unverified / duplicate / rejected_restricted / fetch_failed;
  - `missed_by_system`;
  - a guarded live fetcher.

  The item is written to step 1 with `available_at` = submission time. The worker runs it as an `ingest_doc` job.
- **2.28** Orchestrator mode `supplement`:
  - incremental collection from the system watermark;
  - its own snapshot;
  - a new analysis version per event (supersedes the original), with user items in the trace (unverified only as gaps);
  - `user_supplement` forecasts that are never primary.

  The main line ignores supplement rows.
- **2.29** On the ① page:
  - "＋ 添加信息" (link or text, categories, note);
  - verification progress and check details;
  - "继续分析 →".

  A new page `/stock/<T>/supplement/<run>` compares before and after. New APIs:
  - `POST/GET /api/securities/{id}/submissions`
  - `GET /api/submissions/{id}`
  - `POST /api/pipeline-runs` with `mode: supplement`
  - `GET /api/pipeline-runs/{id}/supplement`
- Tests: `test_submissions.py` (8), web unit tests `submissions.test.ts`, e2e `submissions.spec.ts`. OQ-71.

## Phase 2 · 2.26 stock detail three-step view (AC-58) — 2026-11-29
- The stock page has a three-step bar: 概览 · ① 信息采集 → ② 分析与推理 → ③ 预测. Step 1's numbers come straight from
  `collection_runs.counts`.
- New page `/stock/<T>/collection`:
  - the channel × category matrix (cells link to the filtered list);
  - disposition buckets;
  - filters and title search;
  - the full item list, 50 items a page, with reasons and the four times;
  - restricted items shown as a placeholder only.
- New page `/stock/<T>/reasoning`: the reasoning trace step by step and the explanation statements. Each citation
  jumps to its collection item (on whichever page it sits, highlighted) or to the quote it cites.
- New APIs `GET /api/securities/{id}/collection` and `GET /api/snapshots/{id}/reasoning`. Collection items stay
  researcher+.
- Fixed a React hydration error on the stock page: the 2.25 chart's SVG `<title>` rendered as split text.
- New e2e tests `steps.spec.ts` (540-item paging, 390px, screenshots) and `hydration.spec.ts`. OQ-70.

## Phase 2 · 2.24–2.25 live schedule slots and the forecast-vs-actual card (AC-54) — 2026-11-29
- **2.24** `sr/jobs/slots.py`, with `config/live.yaml` `slots`:
  - a prewarm job 120 s before each slot;
  - slot forecasts are claimed before other jobs due at the same time;
  - slot outcomes are on_time, missed or absent;
  - `slot_missed|…` alerts are opened once (`pipeline_failed`, warning).
- The simulated live day now runs from the 08:30 prewarm to the 16:30 check and reports slot publish delays
  (p95 ≤ 90 s on the synthetic day).
- `sr schedule <date> --enqueue …` and `sr worker --slots` are added.
- Forecast-vs-actual rows are written live: after publishing, on each snapshot for open forecasts, and with the rollups
  after each settlement.
- **2.25** The stock page has a new "预测与实际" card:
  - the settled slot forecast's two curves, its result and residual;
  - the current slot forecast;
  - accuracy by window ("样本不足" below 30 settled);
  - a table view and a hover readout.
- New e2e test `fva.spec.ts`, with screenshots. OQ-69.

## Phase 2 · 2.22–2.23 quality / validity views, industry templates and cross-industry policy reading (AC-49 P2, AC-50) — 2026-11-29
- **2.22** Monitor cards show stale data with the last valid time (ET) and mark snapshots past `valid_until` as
  "已过期". The predictions list, stock detail and prediction detail show the derived display state:
  - superseded predictions are greyed out, with a link to the new version;
  - expired ones show "已过期，待结算";
  - settled ones show "已结算".
- `apps/web/lib/validity.ts` mirrors the SQL views, served through `DataSource.validity()`. Migration
  `0011_validity_grants.sql` lets signed-in roles read the 0005 views (RLS still applies). New e2e test
  `validity.spec.ts`, with screenshots.
- **2.23** `industry_templates` v2: event types for bank / biotech / generic and generic metrics (closes OQ-09).
- `config/cross_industry.yaml` + `sr/events/cross_industry.py`: each security reads an event through its own
  template. For export controls, semiconductor gets "收入敞口" and bank gets "无直接敞口".
- Synthetic inactive test companies (`config/test_companies.yaml`) never enter the first-release list or scoring. OQ-68.

## Phase 2 · 2.19–2.21 macro, court dockets, Form 4, expectation chain (AC-46–AC-48); contract-0.7.6 — 2026-11-28
- **contract-0.7.6** (append-only, migration `0010_sources_p2.sql`): `macro_releases`, `insider_transactions`,
  `docket_entries`, `expectation_snapshots` become tables (fields unchanged); new `milestone_candidates` with
  `review_milestone_candidate()` (reviewer+). New data sources `src_alfred`, `src_courtlistener`.
- **2.19** `sr/evidence/sources/alfred.py`, `sr/macro/releases.py` (`config/macro.yaml`): ALFRED vintages, first
  release kept, revisions as new rows, point-in-time readers that refuse future vintages; `sr macro-backfill`.
- **2.20** `sr/evidence/sources/courtlistener.py`, `sr/events/dockets.py` (`config/dockets.yaml`): deduplicated docket
  entries, order/judgment/verdict → milestone candidates awaiting review, source outages recorded as `source_down`;
  `sr dockets`; page `/ops/milestones` and API `/api/ops/milestone-candidates` (+ `/{id}/review`).
- **2.21** `sr/evidence/form4.py`, `sr/evidence/insider.py` (`config/insider.yaml`): Form 4 parsing (10b5-1 via
  checkbox or footnote), transactions stored with EDGAR acceptance time, features/evidence from P/S outside plans
  only, A/M/F display-only; `sr/events/expectation_store.py`: revision chain with point-in-time reads.
- Synthetic fixtures (虚构): ALFRED CPI body, CourtListener docket, Form 4 XML; `FRED_API_KEY` and
  `COURTLISTENER_API_TOKEN` placeholders in `.env.example` (live use only). OQ-67.

## Phase 2 · 2.17–2.18 event outcome settlement and conditional forecasts (AC-43–AC-45) — 2026-11-28
- **2.17** `sr/settle/event_outcome.py` + `config/event_outcome.yaml` (eo-0.1): event questions settle on official
  confirmation of a resolving milestone (company 8-K, regulator release, court order), recording
  `public_confirmation_at` and `legal_effective_at` separately and judging the deadline on public confirmation;
  no resolving milestone by the deadline → `no_confirmation` (not unsettleable); official sources in conflict →
  `manual_review` (nothing written; `resolve_manually` for the reviewer); only unofficial sources →
  `unsettleable/source_unverifiable`. Regulatory clearance never settles a closing question (AC-44).
- **2.18** conditional forecasts: `awaiting_trigger → awaiting_settlement` when the condition is publicly confirmed
  before its deadline, t0 = first sync qualifying quote after the trigger (next open when outside hours or < 15 min
  left), settled like regular_to_close with `triggered = true`; otherwise `not_triggered`, outside the hit-rate
  denominator, counted in `trigger_rate` (`quality_summary`, `trigger_rate()`).
- `settle()` dispatches by target track and shares one append-only writer (`append_settlement`); the worker's
  `settle_due` handler loads quotes only where the track needs them.
- Web: event page lists milestones separately (approval vs closing, with a note); prediction page shows the event
  question, condition, scenarios, public / legal times and trigger time; fixture deal event (虚构) and e2e
  `events.spec.ts`. No contract change (fields existed since contract-0.4). OQ-66.

## Phase 2 · 2.11–2.14 source health, alerts, ops pages, deployment, runbooks + drill (AC-36) — 2026-11-28
- **2.11** `sr/ops/health.py`, `alerts.py`, `notify.py` (`config/ops.yaml`): one `data_source_health` row per source
  per minute (from the evidence poller and md-ingest), `source_down` warning at 5 min and critical at 15 min,
  `quote_stale` for the market feed in regular hours, `source_latency`, `settlement_backlog`; alerts close on
  recovery. Notifications go to the log unless Slack / email is switched on in config. The live loop runs the checks.
- **contract-0.7.5** (still unreleased, append-only): `alerts.acknowledged_at`; migration `0009_ops.sql` with
  `ack_alert` (first acknowledgement kept) and `requeue_dead_job` (admin).
- **2.12** pages `/ops/sources` and `/ops/jobs` (alerts with acknowledge, queue counts, dead letters with admin
  requeue); API `/api/ops/sources`, `/api/ops/jobs`, `/api/ops/alerts`, `…/ack`, `…/requeue`.
- **2.13** `infra/docker/worker.Dockerfile`, `infra/deploy.md`, manual-only `.github/workflows/deploy.yml`,
  `scripts/backup_db.sh`, `scripts/verify_parquet_backup.py`. Defined, not deployed (no environment exists yet).
- **2.14** runbooks for all 11 appendix-B cases (`docs/runbooks/`); drill of source outage, stale quotes,
  settlement backlog and worker crash (`uv run python scripts/drill.py`), record `docs/runbooks/drills/2026-11-28.md`
  — all four pass.
- Tests: AC-36 (5 min warning, 15 min critical, notified once each, acknowledged once with who and when, viewer
  refused, closed on recovery), quote-stale timing, backlog open / close, admin-only requeue, notifiers build their
  requests without sending, the drill; e2e for the ops pages. OQ-65 adopted (routine).

## Phase 2 · 2.09–2.10 new-company onboarding stages 1–5 (AC-32) + contract-0.7.5 — 2026-11-28
- **contract-0.7.5** (append-only): new immutable table `onboarding_audit`; `llm_calls.purpose` adds
  `draft_profile`; checklist items may carry `label`, `stage`, `detail`. Migration `0008_onboarding.sql` with the
  page's checked functions (create, advance, block, unblock, admin-only waive with a reason, approve profile,
  reject). Version constant, examples and generated code updated; the contract test reads `alter type … add value`.
- `sr/onboarding/`: resolve (SEC ticker file + submissions; drafts for new tickers with tier `inactive`), profile
  draft (latest 10-K / 20-F ingested; items with verbatim quotes via `sr/llm/profile.py`; paid drafting off until
  approved), sources and peer basket (`bm_semis_peer_ex_<ticker>`, effective the next day), backfill report
  (years, coverage, qualifying, sync, news timing), D-35 validation, and `advance_onboarding` (DC §6.1) with audit,
  block + alert, waiting for review; the worker's `onboarding_step` job chains automatic stages.
- Web: `/ops/onboarding` list + new, detail with stage track, checklist, backfill report against D-35, profile
  review (drafted items with quotes, template, key metrics, IR feed), advance / block / unblock / reject, admin
  waivers, audit trail; API `/api/ops/onboarding[/{id}[/{action}]]`. Fixture mode simulates the flow.
- Tests: AC-32 end to end on synthetic SEC fixtures (fictional CIKs) and a synthetic history — TSM resolved, profile
  approved, basket built, report complete, blocked on news timing 80 % < 90 % and the D-32 approval, admin waivers
  audited (researcher refused, empty reason refused, audit rows immutable), back to `data_validated`; history gates
  (< 3 years, no 1-second history, 90 % coverage); unresolvable tickers block; rows validate against the schemas.
  e2e: onboarding flow with the admin waiver and the viewer refused. OQ-64 adopted (routine).

## Docs · Sync risk-0.2 / roadmap-0.3 design docs — 2026-11-28
- New `docs/roadmap/DOWNSIDE_RISK_WARNING_CN.md` (risk-0.2): downside-risk warning and drawdown monitoring (design
  only; not implemented — the module gets its own build prompt).
- `docs/roadmap/ROADMAP_EXTENSIONS_CN.md` roadmap-0.2 → roadmap-0.3: companion risk doc, risk gate row
  (G-R1–G-R8), §2.5, fourth live clock; other gate values unchanged.
- `docs/BUILDING_MASTER_PLAN.md`, `docs/DEVELOPMENT_PHASES.md`: still 0.7; only the roadmap pointer line updated
  (now also points to the risk doc, with `roadmap/` paths). The master plan keeps D-05–D-12 `confirmed`.
- New `docs/research/AI_INDUSTRY_OUTLOOK_2027_2028_CN.md` (internal industry research; not investment advice).
- `docs/README.md`: rows for the two new files.
## Phase 2 · 2.07–2.08 + 2.15 market pages, one-click run, e2e (AC-34, AC-35 page side) — 2026-11-28
- **Migration `0007_app_roles.sql`** (DC §10, D-26): roles from JWT `app_metadata.app_role`; read policies for
  every table (viewers: displayable prediction tiers, public evidence, their own runs); no write grants. The page's
  writes are three checked functions: `request_pipeline_run` (viewer live + reuse only; 60 s same-request dedupe;
  queues a `pipeline_step` job), `cancel_pipeline_run`, `request_refresh`. Realtime publication for runs, steps
  and snapshots (Supabase only). Contract fields unchanged.
- **Python**: `pipeline_step` worker job adopts the queued run (same idempotency key); pipeline jobs commit their
  own steps so an injected failure is retried and resumes at the failed step (AC-35); the orchestrator stops
  between steps when a run is cancelled and keeps what was published.
- **Web (2.07)**: data-source layer (Supabase with the user's session / RLS, or `DATA_SOURCE=fixture` with
  SYNTHETIC data from the contract examples), 8 s timeout. Pages: monitor (cards, quality badge, refresh), stock
  detail (snapshot, predictions, events, 运行), predictions list + detail (locked inputs, settlement versions),
  events list + detail (`?version=n`), sign-in, run panel + history + progress (DP 2.08: polling + Realtime,
  cancel). Five states (normal, loading, empty, timeout, failure) and a not-found view. Route Handlers per DC §6:
  securities, snapshot, refresh, predictions, events, pipeline-runs (create / list / get / cancel).
- **e2e (2.15)**: Playwright on the fixture build — five states with screenshots (desktop and 390 px), detail
  pages, one-click run to completion, repeat request → same run, cancel, viewer limited to live. CI runs them and
  keeps the screenshots as an artifact. Onboarding e2e waits for 2.09–2.10.
- OQ-63 adopted (routine). Tests: 528 Python (7 new) + 15 web unit + 10 e2e; `make check` and the fresh-database
  replay pass.

## Phase 2 · 2.01–2.06 live data and scheduling (AC-17, AC-18) on a synthetic feed — 2026-11-28
- **2.01 md-ingest** (`sr/marketdata/live.py`): vendor ticks → the 1-second layer (newest quote received by each
  second; late older quotes counted, never applied), a store that refuses reads past its clock, immutable Parquet
  parts every 5 s, vendor latency p50 / p95 and stale symbols. `SimulatedFeed` replays the synthetic fixture as live
  ticks with outage windows; `ParquetQuoteStore` lets `sr worker` read the flushed parts. No vendor adapter (D-13).
- **2.02 queue / worker / scheduler** (`sr/jobs/`): idempotent enqueue, `FOR UPDATE SKIP LOCKED` claim, backoff
  2^n × 15 s, dead letter + `pipeline_failed` alert, 5-minute lock reclaim; handler writes and completion commit
  together. The scheduler queues a session's 5-minute snapshots and sched-0.1 slot runs once (deterministic keys).
  Handlers: `build_snapshot`, `run_forecast` (pipeline per slot), `settle_due`, `analyze_event`.
- **2.03 move rules** (`config/market_move_rules.yaml`, `sr/snapshot/triggers.py`): `move_abs_v1` unchanged,
  `move_rel_basket_v1` (2 pp vs the basket over 15 min), `volume_spike_v1` skipped until volume exists; 15-minute
  cooldown. The old `snapshot.yaml` block moved here.
- **2.04 live evidence** (`sr/evidence/live.py`): per-source cadence, overlap, failure backoff (a failure is never
  "no news"), one collection run per live security per poll round; licensed news interface present and disabled.
- **2.05 profiles and impact**: profile v2 for the pilot four (`config/profiles.yaml` → seed `0004_profiles.sql`;
  draft relations, exposure levels `unknown` until reviewed); `sr/events/exposure.py` adds read-through links
  from the profiles in force and one impact record per linked security (direction `unknown`). An AMD-only order
  gives AMD `direct`, NVDA `competitive_read_through`, MU `supply_chain_read_through`, AVGO nothing.
- **2.06 quality report** (`sr/eval/quality_report.py`, `uv run sr quality`): abstentions, unsettleable outcomes
  and snapshot quality by reason.
- CLI: `uv run sr live --symbols NVDA,AMD,AVGO,MU --dry-run` (no database), `uv run sr worker [--once]`,
  `uv run sr quality --from … --to …`.
- Acceptance (`tests/test_live_day.py`, simulated live session on the synthetic feed): **AC-17** four securities ×
  78 scheduled snapshots 09:30–15:55 each, event snapshots for subjects and read-through links, event
  available_at → snapshot p95 well under 60 s; **AC-18** a 2-minute feed outage → the 10:00 snapshot `stale`, the
  10:00 slot forecasts `abstained/stale_quote`, the quality report counts them, the 10:05 snapshot `ok` again.
- Performance: `sync_points` uses dict lookups instead of per-row pandas `.loc` (event reactions and the relative
  move rule several times faster; same results).
- SQL assertion counts profile companies, not rows, and checks the v2 relations. OQ-58 to OQ-62 adopted (routine).
- Tests: 521 Python (28 new) + 4 web; `make check` and the fresh-database replay pass.

## Phase 1 · 1.20 acceptance on synthetic data — 2026-11-28
- `docs/acceptance/phase1.md`: every Phase 1 acceptance criterion (AC-06 to AC-16, AC-27, AC-30, AC-34 P1,
  AC-37 to AC-42, AC-49 P1, AC-52, AC-53, AC-56, AC-57, the line-by-line report) mapped to the tests that prove it.
  All pass on synthetic data; AC-30's real evaluation waits for 1.18 (reviewed labels + a paid, approved run),
  AC-40 / AC-42 screens belong to Phase 2 pages, and the real-data re-run waits for the D-13 vendor sample.
- New test: AC-34 through the CLI itself (`sr run … --mode replay`, then `--mode dry_run` writes no predictions).
- Tests: 493 Python + 4 web; `make check` and the fresh-database replay pass.

## Phase 1 · 1.26 schedule replay + forecast vs actual + accuracy rollups (AC-52, AC-53) + contract-0.7.4 — 2026-11-28
- **contract-0.7.4**: `forecast_vs_actual` and `forecast_accuracy_rollups` get tables (migration
  `0006_forecast_vs_actual.sql`, fields unchanged, RLS on, enum `rollup_window`); derived data rebuilt after
  settlement, never written back to predictions. Version constant, examples, generated code updated; the contract
  test's SQL parser now reads quoted identifiers.
- `sr/eval/fva.py`: forecast path (locked quantiles × sqrt(t/T)), actual minute path from quotes received by the
  refresh time (end point = the reporting settlement), outcome / hit / Brier, inside_p80 / p90, residual,
  abs-move error. `sr/eval/rollups.py`: primary forecasts by security × target × group (`all`, `slot:<id>`) ×
  window; counts always, metrics only from 30 settled; calibration bins. `replay_day` refreshes both.
- Forecasts: direction predictions publish a display `interval` (sigma normal quantiles); `targets` parameter;
  `regular_to_close` / `next_regular_session` slot forecasts abstain `model_not_validated` (no model yet). The day
  replay and pipeline run all six sched-0.1 slots.
- Fixes found by the AC-52 replay: an empty quote window (08:30 pre-market) crashed the snapshot step; a 16:30 slot
  merged into the 14:30 snapshot because snapshots only read the last 60 s of quotes (now since the open) and lost
  its slot because sampling used the snapshot time (now the trigger time; reuse is slot-aware). A calibration-bin
  floating-point edge (0.6 / 0.1 = 5.999…) is handled.
- OQ-57 adopted (routine). Tests: 7 new (six slots, late 11:30 -> slot_missed, half day, path end points to 1e-9,
  no later data, rollup counts and the 30 threshold, predictions untouched).

## Phase 1 · 1.21 corporate actions: raw quotes, adjusted settlement, ticker changes (AC-37) — 2026-11-28
- `sr/marketdata/corporate_actions.py` (ca-0.1, `config/corporate_actions.yaml`): `record_action` (ticker change
  -> closes the open ticker row at ex_date and adds the new one), `resolve_ticker` (point in time),
  `actions_crossing` (ex_date in the window's sessions or effective_at inside it, known by the run), `adjust_start`
  (split / reverse split ÷ ratio, cash dividend ≥ 0.5 % of the previous close subtracted, unknown ratio or
  spin-off / delisting -> `corporate_action`), `back_adjust` for research-library prices.
- Settlement restates the start price across actions (stock: unknown -> `unsettleable/corporate_action`;
  basket member: unknown -> counted missing) and says so in `reason_text`; `reference_quotes` stay raw. An action
  learnt later appends a corrected settlement version.
- OQ-56 adopted (routine). Tests: 7 new (hand-calculated 10:1 split across a two-day window, raw quotes kept,
  unknown ratio, constituent missing, late action -> v2, dividend threshold, back-adjust, ticker change).

## Phase 1 · 1.25 scenario tests: after-hours +8 %, after-hours basket missing, rumour -> confirmation (AC-39..41) — 2026-11-28
- `sr/snapshot/triggers.py`: `detect_market_move` (rule `move_abs_v1`: |move| >= 3 % vs the regular close outside
  regular hours, vs 15 minutes earlier inside them) -> a `market_move` snapshot trigger.
- `sr/calendar/windows.next_session_start_bound`: next-session windows start no earlier than 09:31 ET (D-10).
- Snapshot summary outside regular hours without a basket: "盘后基准不可计算，仅显示绝对涨跌" (AC-40).
- `publish_explanation`: media-report evidence on an event not yet primary-confirmed adds "未经证实：…" to
  `unexplained` and the `unconfirmed_evidence` data gap; dropped once confirmed (AC-41). Fixes: the first analysis
  of an event published here now gets `analysis_kind = flash` and a default event-outcome readiness.
- `services/py/tests/scenarios/test_after_hours_move.py`, `test_rumor_to_confirm.py` (DP names prefixed `test_`
  for pytest): 16:20 ET earnings + post-market +8 % -> market_move post-market snapshot with the analysis, no
  regular_60m published, next-session start 09:31; basket missing after hours -> relative null, wording shown;
  rumour -> v1 未经证实, 8-K -> v2 supersedes v1, evidence primary_confirmed, v1 unchanged.
- OQ-55 adopted (routine). Tests: 5 new.

## Phase 1 · 1.24 valuation background, explanation only (AC-42) — 2026-11-28
- `sr/events/valuation.py` (val-0.1, `config/valuation.yaml`): `valuation_context` gives `{as_of, fwd_pe,
  fwd_pe_pctile_3y, peer_median_fwd_pe, ev_sales_ntm?, source_id, note}` from values available by the analysis
  time (3-year percentile needs >= 60 values; peer median needs >= 3 peers no older than 7 days); peers from
  `company_profile_versions.valuation_peers`, else the benchmark basket. `NoValuationSource` (the default until
  D-16) gives no context, so the key is absent and the row is hidden. `publish_explanation(valuation=…)` puts it
  into `market_explanation`.
- AC-42 guard: `check_feature_inputs` raises `ExplanationOnlyField` for valuation fields in the model design
  matrix, the publish-time feature row and `event_feature_inputs`.
- OQ-54 adopted (routine). Tests: 10 new.

## Phase 1 · 1.23 run state, source issues, display_state view (AC-49 Phase 1 part) — 2026-11-28
- `sr/snapshot/quality.py` (quality-0.2): the snapshot quality / run-state rules moved out of the builder;
  per-source problems from the collection run (`timeout` / `error`, or latency > 60 s) become `quality_issues`
  in the DC shape and make the snapshot `partial` / `degraded`.
- Migration `0005_validity_views.sql`: `prediction_display_state_at(t)` (settled > superseded with the newer id >
  expired > current, only predictions published by t) and view `prediction_display_state`;
  `security_snapshot_current_at(t)` (latest snapshot per security by t, `expired`) and view
  `security_snapshot_current`. Views are `security_invoker`, so table RLS applies through them.
- OQ-53 adopted (routine). Tests: 8 new (source issues, assess order, degraded snapshot, last_valid_at,
  snapshot expiry and point-in-time, the four display states, abstained expiry, security_invoker).

## Phase 1 · 1.19 minimal read-only replay page — 2026-11-28
- `apps/web/app/(market)/replay/page.tsx` (list) and `apps/web/app/(market)/replay/[prediction_id]/page.tsx`
  (one prediction: forecast, snapshot, 12 locked fields, model, t0 / end quotes, settlement and reason, checks),
  server-rendered at request time from the JSON reports `sr replay` now writes to `data/replay/reports/`
  (`write_json_reports`, `synthetic` flag from the provider). `apps/web/lib/replay.ts` validates prediction ids and
  keeps reads inside the report directory. Home page links to it; its scope note now follows CLAUDE.md
  (internal team only, not investment advice).
- Web tests: `pnpm --filter web test` (Node's test runner, `--experimental-strip-types`); added to `make check`
  and CI, whose node job moves to Node 22. Verified by building the app and fetching the pages for 8 synthetic
  reports (all fields shown; unknown / traversal ids return 404). OQ-52 adopted (routine).

## Phase 1 · 1.17 day replay + line-by-line verification report — 2026-11-28
- `sr/replay/runner.py`: `replay_day` runs the pipeline at each scheduled sched-0.1 intraday slot (replay mode,
  provider limited to the slot time, primary slot samples), settles every published prediction after the close
  with the quotes received by then, and writes `data/replay/<security>_<date>.md` + `.html`.
- `sr/replay/report.py`: `prediction_report` lists the snapshot, locked versions, model + feature row, t0 / end
  quotes, returns, class or move, Brier / pinball and settlement reason, and runs automatic checks (locked keys,
  published before t0, inputs not after publication, end quote at/after the target time, one reporting
  settlement, hit consistent); Markdown + escaped HTML; a day summary table.
- CLI: `sr replay --security --date --fixture` and `sr report --prediction`; shared model / history defaults.
- OQ-51 adopted (routine). Tests: 6 new (8 slot predictions settled, all checks pass, acceptance fields present,
  move / abstained reports, inert HTML, a t0 before publication is flagged).

## Phase 1 · 1.16 one-click pipeline + `sr run` CLI (AC-34 Phase 1 part) — 2026-11-28
- `sr/pipeline/orchestrator.py`: `run_pipeline` writes `pipeline_runs` + 8 `pipeline_run_steps` per security
  (collect -> verify -> analyse -> snapshot -> readiness -> infer -> publish -> schedule settlement) with statuses,
  attempts, details and errors; modes `replay` (point-in-time provider) and `dry_run` (savepoint rolled back, only
  the report rows kept); reuse when inputs are unchanged (`outputs.reused`), `force_recompute` -> separate
  `on_demand` forecasts; resume of a failed run from its first unfinished step; settlement scheduled as
  `settle_due` jobs. `sr run --mode replay|dry_run` in `sr/cli.py`.
- Fix found by the replay guard: inference read market data at the publish time (600 ms after the snapshot);
  features, sigma and HAR history now read at the snapshot's `analysis_as_of` (OQ-48 updated).
- `forecast_snapshot` gains `publish_now` (dry run) and `force_recompute_tag`. OQ-50 adopted (routine).
  Tests: 8 new (8 steps, equal to step-by-step, reuse, force recompute, dry run writes nothing, failure + resume,
  collection with sources, provider refusing later data).

## Phase 1 · 1.15 settlement: direction + move, idempotent, append-only versions (AC-14, AC-15, AC-27) — 2026-11-28
- `sr/settle/settle.py`: `settle()` starts from the attached t0 quotes (attaching them if missing), finds the end as
  the first sync qualifying quote at or after `target_end_at` within 30 s (D-07), and uses only quotes received by
  the run time (DC §4). Direction: outcome by the locked threshold, hit, Brier; move: `abs_relative_move_pp`,
  `pinball_loss` per quantile, `quantile_hits`. Halt / no start or end quote / basket -> `unsettleable` with the DC
  `invalid_reason`; `reason_text` in Chinese. An identical result returns the reporting version unchanged; a
  changed one (a delayed quote arrived) appends version n+1 and moves the reporting flag. Windows not over ->
  `not_due` (nothing written); abstained predictions are never settled. `quality_summary` keeps unsettleable
  predictions out of the hit-rate denominator (AC-15).
- Tests: five hand-calculated settlements (four direction incl. the ±threshold boundary, one move with pinball and
  hits), three runs = one row, correction -> v2, halt, missing start / end quotes, timing guards. OQ-49 adopted
  (routine). The 1.14 entry's test count was 419 Python tests; `make check` reported 422 with the contract suite.
  Tests: 435 Python.

## Phase 1 · 1.14 inference, atomic publish, immutability (AC-13, AC-27 forecast part) + contract-0.7.3 — 2026-11-28
- **contract-0.7.3**: `model_versions` table (migration `0004_model_versions.sql`; fields unchanged since
  contract-0.7, schema `x-tabled` now true); `prediction_runs.model_version_id` / `baseline_model_version_id`
  reference it; a registered model's content is immutable (trigger), only `status` moves; RLS on. Version constant,
  examples, generated TS / pydantic and the SQL assertions updated. Routine bump under the user's standing approval
  (OQ-48). Training runs now register their models (market_logit + class_frequency baseline; har_vol + gbdt).
- `sr/forecast/run.py` (forecast-0.1, `config/forecast.yaml`): one run + prediction per target
  (regular_60m -> market_logit, regular_60m_move -> gbdt) per snapshot; abstain reasons from market state,
  readiness, data quality, D-18, the sched-0.1 180 s miss rule (`slot_missed`) and sigma (`insufficient_data`);
  sampling rule / primary per D-23 and D-43 (schedule slot, event_first then revision with `supersedes`, …);
  `edge_vs_baseline` = Σ(p − b)² vs class_frequency; locked versions; tier `internal_shadow` unless the model is
  live; artifacts checked against their registered SHA-256 (`ArtifactMismatch`).
- `sr/forecast/features.py`: the feature row at publish time with the dataset's own functions (minute-end mids,
  quotes received by publish, sigma / HAR only from ended windows); `LookaheadError` on later data.
- `sr/forecast/publish.py`: runs + predictions in one transaction, idempotent; `attach_t0` sets t0 (first sync
  qualifying quote after publish, `published_at < t0 quote_ts`), benchmark quote ids, `target_end_at` and moves
  the status to `awaiting_settlement`. The DB trigger rejects changes to published probabilities / quantiles and
  deletes (tested).
- OQ-48 (inference rules) adopted (routine). Tests: 419.

## Phase 1 · 1.13 expected-move models: HAR baseline + GBDT quantiles (AC-27 training part) — 2026-11-28
- `sr/train/models/har_vol.py` (move-0.1, `config/move.yaml`): RV_d / RV_w / RV_m = mean |relative return| over
  the previous 1 / 5 / 22 sessions (earlier sessions only); OLS on logs; quantiles = scale × calibration-split
  ratios; JSON round-trip.
- `sr/train/models/move_quantile.py`: HistGradientBoosting quantile regressors for p50 / p80 / p90 on the HAR
  terms + the 20 market features, seeded, split-conformal shift on the calibration split, no crossing, >= 0.
- `sr/train/move.py`: metrics per subset / group — `pinball_loss`, `interval_coverage` and `interval_width` per
  quantile (`group_key` "all|p80"), `n_effective`; the HAR comparison is `pinball_loss` with
  `reference_model = har_vol` = model − HAR with a trading-day block-bootstrap CI; HAR's own metrics under
  `har_vol:<group>`. `run_training` now dispatches on the dataset target (`regular_60m_move` writes
  `har_vol.json` + `move_quantile.pkl` with SHA-256s).
- OQ-46 confirmed (defaults). OQ-47 (move models) adopted under the user's standing approval for routine defaults.
  Synthetic check: calibration coverage hits nominal within 2 pp; on a 20-day validation split the quantile model's
  pinball is 0.011 below HAR (CI -0.028 to 0.003) and HAR p80 coverage is 77.5 %. Tests: 413.

## Phase 1 · 1.12 first training run: baselines, market_logit, calibration (AC-16) — 2026-11-28
- `sr/train/train.py` (train-0.1, `config/train.yaml`): `market_logit` = L2 multinomial logistic regression
  (scikit-learn, lbfgs, C = 1) on 20 market features (train split; missing -> train median, standardised),
  calibrated on the calibration split by `sr/train/calibrate.py` (isotonic one-vs-rest when >= 300 rows, else
  Platt; JSON-serialisable, applies with numpy). References (D-30): class_frequency, always_flat, persistence
  (latest window ended by the sample time). Metrics per subset (train / calibration / validation) and group (all,
  security): brier, log_loss, hit_rate, ece, coverage, n_effective (trading days), BSS vs each reference with a
  2,000-draw trading-day block-bootstrap CI. `run_training` writes `training_runs` (queued -> training ->
  calibrating -> evaluating -> completed, or failed with an error code) and append-only `training_run_metrics`;
  the model artifact goes to `data/models/<run>/market_logit.json` with its SHA-256. Same dataset + config + seed +
  code returns the existing run (idempotency key). A dataset that failed its availability check, or a row whose t0
  is not after its sample time, fails the run (`availability_check_failed`).
- New dependency: scikit-learn (services/py). OQ-45 confirmed (defaults). OQ-46 (training rules; `model_versions`
  table + contract-0.7.3 proposed for 1.14) proposed, awaiting user. Synthetic check: with a planted signal the
  validation BSS vs class_frequency is +0.31 (CI 0.23-0.39); without one it is -0.005 (CI spans 0). Tests: 404.

## Phase 1 · 1.11 dataset build: splits, embargo, event clusters, exclusions — 2026-11-28
- `sr/labels/window.py`: the 60-minute window label shared with settlement (1.15): t0 = first sync qualifying
  quote after publish (<= 30 s), end = first at/after t0 + 60 min (<= 30 s, D-07), relative return; halt / LULD
  in the window -> `halted`; an unfinished window raises `LookaheadError`.
- `sr/train/dataset.py` (ds-0.1, `config/dataset.yaml`, label lbl-0.1): rows on the 5-minute grid per security,
  D-18 availability, direction class by k × sigma-0.1 from earlier sessions only (`regular_60m_move`: |relative|),
  fs-0.2 features from 1-minute mids labelled by minute end; event clusters (event + 2 sessions, overlaps merged),
  `news_time_unknown`; time-ordered splits 0.70 / 0.10 / 0.10 / 0.10 of trading days with a 1-day embargo and
  cluster integrity (`crosses_split_boundary`); exclusion counts, class balance (quantiles for the move target),
  availability audit; rows + manifest written under `data/datasets/<id>/` (gitignored) and one
  `training_dataset_versions` row. A rebuild is a new version (`parent_dataset_version_id`).
- `FixtureProvider.security_ids`. OQ-44 confirmed (defaults). OQ-45 (dataset rules) proposed, awaiting user.
- Known limit: about 1.5 s per security-day on synthetic 5-second data (the sync search and ~40 pandas feature
  calls per row); a vectorised build is needed before multi-year real data (D-13). Tests: 393.

## Phase 1 · 1.10 security snapshots + same-watermark merge — 2026-11-28
- `sr/snapshot/builder.py` (snapshot-0.1, `config/snapshot.yaml`): `build_snapshot` writes
  `security_state_snapshots` with evidence / market watermarks, market state (pre / regular / post / closed /
  halted), day return vs the previous official close and relative to the peer basket (weights from
  `benchmark_versions`; basket missing -> relative null, AC-40), the event analyses in force since the previous
  regular close (`new_catalyst_found`), explanation status and summary (DC §8.1 wording on no-news days), data
  quality and run state, `last_valid_at`, `valid_until` (D-41) and prediction readiness (policy day ->
  `market_baseline` only, AC-12; outside regular hours `not_applicable`, D-28). The last stock quote is stored in
  `reference_quotes`. Same-watermark merge: an existing `dedupe_key` returns that snapshot, nothing is written
  (also under a concurrent insert). `schedule()` = D-17 5-minute grid + 09:35 / 15:45 ET session checks;
  `replay_session()` builds a whole session from a point-in-time provider. Quotes received after as_of raise.
- 1.09 helpers `quote_row` / `session_type` in `sr/events/reaction.py` are now public.
- OQ-43 confirmed (defaults). OQ-44 (snapshot rules) proposed, awaiting user. Tests: 379 (AC-11 on the synthetic
  fixture: 80 triggers -> 78 snapshots, 5 minutes apart, no event analyses; AC-12; AC-40; merge; quality; D-41;
  look-ahead).

## Phase 1 · 1.09 market reaction + current explanation + time-order check — 2026-11-28
- `sr/events/reaction.py` (reaction-0.1, `config/reaction.yaml`): sync points (D-06, same rule as `sync.py`);
  `ref_before` = last sync point before the evidence's earliest public time, `ref_asof` = last at/before
  `analysis_as_of` (≤ 30 s old); stock / basket / relative return in the DC `market_reaction` fields; basket
  unavailable -> absolute return only, relative null, `missing_reason=benchmark_unavailable` (AC-40); move start =
  opposite extreme of the relative path over the previous 60 min (OQ-43). Cited quotes are written to
  `reference_quotes` (`rq_<ticker>_<yyyymmdd>_<hhmmss>`) so citations resolve. Quotes received after
  `analysis_as_of` raise `LookaheadError`.
- `sr/events/explain.py`: publishes the current explanation as a new analysis version on top of the latest one
  (append-only, supersedes it): `market_reaction`, `market_explanation` + `reasoning_trace` via
  `sr.events.reasoning`, prior cited observed facts carried over, `market_reaction_pending` gap removed,
  `stock_reaction` readiness ready only when the relative return exists. Evidence is read point-in-time.
- Built and tested on synthetic quotes (roadmap-0.2 sequence; no D-13 data). OQ-43 (reaction window and move
  start) proposed, awaiting user. Tests: 366 (AC-10 returns and time order, AC-40, AC-57 timing, negative
  look-ahead tests, synthetic-fixture run, end-to-end DB publish).

## Plan · roadmap-0.2 adopted; trade-execution rules; checker earnings-0.5 (OQ-42) — 2026-11-28
- `docs/roadmap/ROADMAP_EXTENSIONS_CN.md` roadmap-0.2 (user): the 6-month fast route is the current plan. CLAUDE.md
  scope is now research and validation plus, once gates pass, own-funds system trade execution (internal team only);
  new "交易执行" rules: features behind default-off switches, real orders off with no auto-enable, human sign-off,
  Claude never enables real orders, separate `services/trader/` + `trading` schema, paper `BrokerAdapter` first,
  no broker production keys in the repo. Coding sequence: market-data tasks built on synthetic fixtures instead of
  waiting for D-13, then DP Phase 2-3, then contract-1.0 (append-only) and Phase 5-7. MP §12 / DP still say "no
  trade execution"; roadmap-0.2 takes precedence until they are turned into formal phase docs (roadmap §4.5).
- OQ-42 confirmed (defaults). Checker earnings-0.5: values for one metric/basis/period/segment that differ only by
  rounding ("$1.8 billion" vs "$1,779") are one fact; the most precise is kept, rounded copies dropped as
  `rounded_duplicate`; real disagreements stay `conflicting_values`. Eval matching: a prediction with >= 2
  significant figures also matches when it is the gold value rounded (`matching.rounded_match_min_sig: 2`).
  Known limit: trailing zeros are lost in floats, so "$16.0 billion" counts as 2 significant figures. Reviewer
  guide: label the most precise printed figure. Recheck (no API calls): 27 facts restored, 2,229 kept;
  conflicting_values 92 -> 65. Tests: 353.

## Docs · design package 0.7 sync — 2026-11-28
- Synced design package 0.7 (plan/contract/phases 0.7, roadmap 0.1); added training guide, user guide, PPT coverage
  review, business docs. DATA_CONTRACT kept at the repo's contract-0.7.2 (the package copy predates 0.7.1/0.7.2);
  BUILDING_MASTER_PLAN takes the package text (roadmap pointer, internal-team-only §12 / D-33) but keeps
  D-05–D-12 `confirmed`. New `docs/TRAINING_AND_USAGE_GUIDE_CN.md` (the older `docs/business/` copy is kept);
  `docs/roadmap/ROADMAP_EXTENSIONS_CN.md` added; roadmap references point to `roadmap/`.
- Not yet updated: `config/decisions.yaml` D-33 still has the old "对外开放 / 精选用户" wording.

## Phase 1 · 1.18 checker earnings-0.4; recheck keeps reviewer edits — 2026-11-28
- Checker earnings-0.4: bare parenthesised table headers set the scale (`(Millions)`, `(Millions except
  percentages)`, `(Billions)`, `(Thousands)`; parentheses required, so prose "millions of units" does not).
  AMD prints its corporate-data and cash-flow tables this way. All 357 drafts rechecked (no API calls): 31 facts
  restored, all AMD (Data Center operating income, operating cash flow, free cash flow, two year-to-date revenue
  totals); kept facts 2,202; `value_not_in_quote` drops 66 -> 35. 9 restored facts have no period and are
  flagged by `check_labels.py` (110 errors in total) for reviewers.
- `prelabel_extraction.py`: the candidates file records `draft_facts_sha256`, a digest of the draft it wrote
  (`facts_digest` in `sr.llm.labels`). `--recheck` and `--replace-drafts` skip drafts whose facts no longer match,
  i.e. a reviewer has started editing them. Reviewer guide §3 notes this. Tests: 348.

## Phase 1 · 1.18 Claude drafts for policy + news; checker earnings-0.3 — 2026-11-26
- Claude (extract-0.3) drafted the 66 policy/news documents: 66 calls, all succeeded; 447,022 in / 42,466 out
  tokens, ~$2.64 at list price; logged to `llm_calls`. Policy: 0 facts kept (95 candidates, all non-metrics).
  News: 54 facts from 3 releases (AMD and NVIDIA quarterly results, a Marvell merger release).
- Checker earnings-0.3: a metric's unit must fit its kind (`checks.kind_units`; money -> USD, pct -> pct,
  per_share -> USD_per_share), e.g. "revenue outlook ±2%" is rejected as `unit_kind_mismatch`. Same rule in
  `check_labels.py`. All 357 drafts rechecked (no API calls): 2,171 facts kept; 4 newly rejected, all wrong.
- OQ-41 confirmed by user (defaults kept). Tests: 344.

## Phase 1 · 1.18 policy + news documents in the eval corpus — 2026-11-26
- `scripts/fetch_public_corpus.py`: 40 Federal Register policy documents (BIS, presidential documents, USTR,
  NIST CHIPS, ITA) and 26 company newsroom press releases (NVIDIA, AMD, Marvell IR RSS). Size caps, round-robin
  across queries, untrusted feed links limited to the configured press-release prefix, defusedxml, generic
  User-Agent (`LiveTransport(user_agent=…)`), <= 1 request/s. Manifest: 357 documents. OQ-41.
- Manifest rows carry `doc_kind` (policy / news); `doc_kind_for` in `sr.llm.labels`. Reviewer guide §6a.
  No drafts yet for the 66 new documents (Claude prelabel pending approval). Tests: 342.

## Phase 1 · 1.18 reviewer guide + label self-check — 2026-11-26
- `docs/labeling/extraction-v0.md` rewritten as the reviewer guide: workflow, field rules for extract-0.3 labels
  (15 metrics, segment, normalised values, signed losses), what to label / skip (OQ-40), common draft problems
  from the 291 Claude drafts.
- `scripts/check_labels.py`: `--queue` (next documents, stratified, with SEC links), `--text` (normalised text
  quotes come from), lint of label files (verbatim quotes, sha, metric/unit/period format, empty periods,
  duplicates, unscaled values, segment/scope) and progress toward 100 reviewed. `stratified` and `lint_label`
  live in `sr.llm.labels`. Tests: 337.
- OQ-40 labelling scope confirmed by user (defaults kept).

## Phase 1 · 1.18 checker earnings-0.2 + drafts rechecked — 2026-11-26
- Fact checker (OQ-39): table-row scales from the nearest document header above the quote; signed losses and
  declines with a cue word; compact "$0.8B"; USD units reject non-USD currency and NT$-printed numbers.
  `check_facts(..., text)` now takes the document text in the earnings pipeline, the eval and the prelabel
  script; `rule_version` earnings-0.2.
- All 291 Claude drafts rebuilt from saved candidates (no API calls): 1,416 → 2,121 kept facts; value-not-in-
  quote drops 880 → 62; 99 NT$ facts now dropped as `currency_not_supported`. Tests: 333.

## Phase 1 · 1.18 Claude drafts for the full corpus — 2026-11-26
- Claude (extract-0.3) drafted the remaining 271 documents: 271 calls, all succeeded; 1,546,196 in /
  580,874 out tokens, ~$17.80 at list price; every call logged to `llm_calls`. All 291 drafts are now Claude's
  (status draft); 1,313 facts kept, 1,770 dropped by the checker (951 `other` metrics, 880 value-not-in-quote,
  77 conflicts). Most value-not-in-quote drops are table rows whose scale sits only in the table header
  (to be addressed by a checker change + `--recheck`, no new API calls).

## Phase 1 · 1.18 corpus + Claude draft trial — 2026-11-26
- Corpus: 291 public SEC documents (NVDA, AMD, AVGO, MU, TSM, MRVL; 111 EX-99 exhibits, 180 filing texts).
  Exhibits found by declared document type from the filing index.
- extract-0.3 (OQ-38): metric/unit enums, `metric_label`, `segment`; 8 more canonical metrics; table-row
  scale markers; company period labels ("third quarter of 2026" -> FY2026Q3, "fiscal 2026" -> FY2026);
  growth rates may exceed 100%; normalised values rounded.
- Claude draft trial on 20 stratified documents (22 calls incl. 3 on the first doc, ~$2 at list price, all
  logged to `llm_calls`): 103 verified draft facts; candidates + drop reasons saved for reviewers.
  `prelabel_extraction.py`: `--replace-drafts`, `--sample stratified`, `--keys/--exclude`, `--log-db`,
  `--recheck` (rebuild drafts from saved candidates, no API calls), cost summary.
- Labelling guide: review focus from the trial (multi-column table periods, GAAP/non-GAAP columns, NT$ figures).
- OQ-37, OQ-38 confirmed by user. Tests: 326 (33 Postgres-backed).

## Phase 1 · 1.18 extraction evaluation set (tooling) — 2026-11-26
- Prompt extract-0.2: facts also carry `direction`, `scope`, `certainty` (D-32 field groups).
- `scripts/fetch_sec_corpus.py` (CIKs from SEC company_tickers.json, 8-K/6-K press-release exhibits + primary
  documents, manifest with raw/text hashes; live mode needs `SEC_EDGAR_USER_AGENT`), `scripts/prelabel_extraction.py`
  (drafts only; paid provider requires `--allow-spend`), `scripts/run_extraction_eval.py`.
- `sr.llm.labels` (gold label model), `sr.llm.eval_extraction` (matching, four field groups, extraction_eval_runs),
  `sr.features.llm_gate` (`require_approved`, `event_feature_inputs`: facts from unapproved prompts are refused, AC-30).
- `docs/labeling/extraction-v0.md` labelling guide; `/data/labels/` committed, raw corpus stays local.
- OPEN_QUESTIONS OQ-36 confirmed, OQ-37 new. Tests: 320 (33 Postgres-backed).

## Phase 1 · 1.22 historical analogues — 2026-11-26
- `sr.events.analogues` (hc-0.1, `config/analogues/hc-0.1.yaml`): past-only cases (available and settled by
  as_of), no self-match within an event chain, match keys event_type + subtype + industry_template +
  market_state (+ surprise bucket for earnings), min 8 cases with relaxation drop_subtype -> peer_group ->
  sector_wide, then `insufficient` with no statistics; median / IQR / share > 0, n, period, sorted case_ids
  (AC-38). `load_cases` builds the point-in-time case library from published analysis versions.
- OPEN_QUESTIONS OQ-36. Tests: 313 (32 Postgres-backed).

## Phase 1 · group 3 (DP 1.27–1.28) — 2026-11-26
- 1.27 `sr.evidence.collection_log.run_collection`: one `collection_items` row per retrieved item (kept, duplicate
  -> original, excluded_irrelevant, excluded_after_asof, excluded_restricted with placeholder only, pending_review,
  fetch_failed); per-source poll status; market data as one summary item; counts and channel x category matrix
  computed from the items; replaying the same window gives the same item set (AC-56).
  `sr.evidence.classify` (rules: channel incl. peer_company, category, relevance, mentions).
  Sources report per-document fetch failures (`FetchFailure`).
- 1.28 `sr.events.citations` (every observed fact / driver / counter statement must cite existing evidence or
  quotes, optionally scoped to the run; otherwise moved to unexplained) and `sr.events.reasoning.build`
  (deterministic market_fact / evidence_fact / timing_check / gap / conclusion steps; LLM-drafted statements are
  citation-checked first; drivers whose evidence is not provably earlier than the move become concurrent events,
  AC-10/AC-57).
- Migration `0003_collection_links.sql`: collection items immutable except links (OQ-34). Earnings and policy
  pipelines now link their collection items to the event.
- Tests: 304 (31 Postgres-backed). OPEN_QUESTIONS OQ-32..35 (defaults confirmed by user 2026-11-26).

## Phase 1 · group 2 (DP 1.07–1.08) — 2026-11-26
- 1.07 earnings: `sr.events.factcheck` (canonical metrics, GAAP/non-GAAP EPS as separate fields, value must be
  printed in its own quote with the right scale, unit normalisation, conflict withholding),
  `sr.events.expectations` (pre-disclosure consensus only; day-precision snapshots must be dated earlier;
  basis must match; AC-09 `no_pre_event_consensus`), `sr.events.earnings` (extract -> check -> event/evidence ->
  comparison -> flash analysis with cited observed facts; market reaction pending D-13).
- 1.08 policy: `FederalRegisterSource` (FR API, date precision), `sr.events.policy` (BIS template: identity
  `policy:BIS:<doc>`, official evidence, milestones by document type, topic -> exposure links, progress
  `effective`, per-security flash analyses with market-baseline-only hand-off).
- `sr.events.readiness` (AC-12 rule from `config/readiness.yaml`), idempotent `ensure_milestone`,
  forward-only `set_progress_status`; configs `earnings.yaml`, `policy_templates.yaml`, `readiness.yaml`.
- Tests: 295 (25 Postgres-backed). OPEN_QUESTIONS OQ-28..31 (defaults confirmed by user 2026-11-26).

## Phase 1 · group 1 (DP 1.03–1.06) — 2026-11-26
- **contract-0.7.2** (OQ-23, approved by user 2026-11-26): evidence/event entities tabled; new `llm_calls`; DC §3.4b.
- `supabase/migrations/0002_evidence_events.sql`: 8 tables, 12 enums, append-only guards (document versions:
  only `visibility` may change; evidence: only `visibility`/`verification_status`; analysis versions and LLM calls
  immutable), events optimistic-lock trigger (row_version +1 only, current pointer never backwards),
  null-reason CHECK for missing publish times (AC-06), view `event_analysis_current`, RLS on.
- `sr.evidence`: `EvidenceSource` protocol; SEC EDGAR (submissions → primary documents) and IR RSS/Atom
  adapters; archive + rate-limited live transports (live needs `SEC_EDGAR_USER_AGENT`); whitespace-insensitive
  content hashing; MNPI screen; local raw store; `ingest` (versions, corrections, duplicates, `analyze_event`
  jobs); `PointInTimeReader` (raises on look-ahead).
- `sr.llm`: provider protocol, fake provider, Claude provider (`claude-opus-5-5`, structured output, no tools,
  refusal fallback); every fact must quote the source verbatim or the call is rejected; calls logged.
- `sr.events`: identity keys, `attach_evidence` (independent-origin counting, derived evidence status),
  milestones, `publish_analysis` with optimistic lock (AC-08).
- Tests: 276 (19 Postgres-backed via `TEST_DATABASE_URL`, run in CI against postgres:17). Synthetic archive in
  `services/py/tests/fixtures/evidence/`. `.gitignore` `data/` anchored to the repo root.

## 2026-11-26 — decisions confirmed
- contract-0.7.1 approved (OQ-01).
- D-05…D-12 confirmed with their default values; status `confirmed` added to the decision-table vocabulary (MP §9, `config/decisions.yaml`). No parameter values changed.
- OQ-03, OQ-10 defaults confirmed. OQ-08 resolved: no backdated basket versions; historical training labels apply `semis_peer_v1` retroactively and record it in `training_dataset_versions.source_versions` (Phase 1 dataset builder must do this).

## Phase 0 — 2026-11-26

### Contract
- **contract-0.7.1** (patch on 0.7, see OPEN_QUESTIONS OQ-01/OQ-03): `securities.security_type` += `etf`, `index`;
  `primary_exchange` += `ARCX`, `XCBO`; `predictions.scenarios` (nullable jsonb).
- `packages/contracts`: 48 entity JSON Schemas (draft 2020-12) + `common.schema.json`; 30 are tabled (`x-tabled`).
  15 examples split from DC §8 (completed per OQ-05/06), all valid. Generated TS (`generated/index.ts`) and pydantic v2
  (`services/py/sr/contracts/_gen`).

### Database (`supabase/`)
- `migrations/0001_core.sql`: 30 tables, 57 enum types, FKs (cycle-safe), probability-sum / weight-sum / lock-field CHECKs,
  primary-scoring rule (D-23/D-48), immutability trigger on published predictions, append-only triggers (snapshots,
  collection items, reference quotes, training metrics, settlements), jobs queue, RLS enabled (no policies yet).
- Seeds generated from `config/*.yaml` by `scripts/gen_seed.py`: 18 securities (4 pilot, 2 batch2, 7 peer_only,
  5 reference), `bm_semis_peer_ex_<pilot>` v1 (11 equal weights) + `bm_soxx_ref`, industry templates, pilot profiles
  (semiconductor), targets td-0.2, schedule sched-0.1, XNYS trading sessions 2026–2027.
- `tests/0001_core_assertions.sql`: AC-01 + 17 expected rejections. `scripts/db_replay.sh` replays everything on a fresh DB.
- Applied to the Supabase project (`supabase db push --include-seed`, migration history recorded).

### Python (`services/py/sr`)
- `calendar`: XNYS session + overrides (D-04), `is_target_available` (D-18/D-28), `next_regular_session` (D-10),
  `schedule_slots` (D-43, half day / holiday / DST).
- `marketdata`: qr-0.1 rules (D-05/D-12), `find_first_sync_qualifying` (D-06/D-07), `MarketDataProvider` protocol,
  Parquet `FixtureProvider` with as_of guard.
- `benchmark.basket` (D-06/D-08), `labels.sigma` (sigma-0.1) + `labels.thresholds` (D-09), `eval.metrics`
  (Brier, BSS ×3 references, pinball), `eval.bootstrap` (day blocks, 2,000, fixed seed), `features` fs-0.2 (D-31).
- `timeguard.LookaheadError`: every time-dependent function refuses data after its as_of.
- 215 pytest cases; ruff + mypy --strict clean.

### Scripts, config, docs, infra
- `scripts/make_fixture.py` (SYNTHETIC NVDA + 11 peers + 5 reference symbols, 2026-12-01, wide spread / 3-min halt /
  stale quote / 2-constituent LULD), `scripts/validate_sample.py` (coverage, qualifying %, sync success % vs D-35).
- `config/`: decisions.yaml (D-01…D-48), quote_rules, sigma, targets, forecast_schedule, benchmarks, universe,
  calendar_overrides, industry_templates, data_sources, eval, features/fs-0.2.
- `docs/data_procurement.md` (all 拟选/未验证), `docs/OPEN_QUESTIONS.md`, this file.
- GitHub Actions CI (python, node, contracts-python-gen, migrations), local pre-commit hooks, Makefile, `.env.example`.
