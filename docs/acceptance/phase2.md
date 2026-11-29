# Phase 2 acceptance (DP 2.16)

Date: 2026-11-29 · contract-0.7.7 · roadmap-0.3 · commit at sign-off: see `git log` (this file's commit)

**Result: every Phase 2 acceptance criterion passes on synthetic data.** "Live" here means the synthetic fixture replayed as live ticks through the real job queue and worker. No real market feed, news licence or deployed environment was involved. What is still needed before Phase 2 counts as done in production is listed at the end. All data used is synthetic (虚构).

How to re-run:
- `TEST_DATABASE_URL=postgresql://… make check` runs ruff, mypy, 623 Python tests, 27 web unit tests, 51 browser tests (desktop + 390 px), the contract checks and the Next.js build.
- The Phase 2 run-time clauses also have their own tests: `services/py/tests/test_phase2_acceptance.py`.

Status key:
- ✅ passes in the test suite.
- ⏳ means the mechanism passes but the criterion also needs a real-world run that is blocked.

| AC | What it checks | Tests | Status |
|---|---|---|---|
| AC-17 | A full live day: the four pilots each get ≥ 70 scheduled snapshots (09:35–15:55, every 5 min); event-triggered snapshots p95 ≤ 60 s after `available_at` | `test_live_day.py::test_ac17_four_securities_full_live_session` | ✅ ⏳ The real feed run needs D-13 |
| AC-18 | A 2-minute feed outage gives a `stale` snapshot and `abstained/stale_quote` forecasts; the quality report counts the reason | `test_live_day.py::test_ac18_feed_outage_gives_stale_and_abstained` | ✅ |
| AC-32 | Onboarding TSM to `data_validated`: the backfill report is complete; any metric under the D-35 gate gives `blocked` with the reason; an admin waiver writes an audit record | `test_onboarding.py` (`test_ac32_*`), `e2e/onboarding.spec.ts` | ✅ Synthetic SEC fixtures with fictional CIKs |
| AC-34 | "运行" writes all 8 steps; unchanged inputs give `outputs.reused = true` and no new forecasts; new evidence gives a new snapshot and forecasts with `published_at < t0 quote_ts` | `test_pipeline.py`, `test_page_runs.py`, `test_phase2_acceptance.py::test_ac34_*`, `e2e/run.spec.ts` | ✅ |
| AC-35 | 3 clicks within a minute give one run; an injected failure is retried and resumes (or `partial`, keeping what was published); on-demand forecasts are not primary; live single-security p95 ≤ 90 s | `test_page_runs.py`, `test_pipeline.py`, `test_phase2_acceptance.py::test_ac35_*`, `e2e/run.spec.ts` | ✅ Each synthetic run takes under a second. Production timing needs staging |
| AC-36 | A source down 5 min gives a `warning` alert, 15 min `critical`; it closes on recovery; acknowledgement is recorded | `test_ops_health.py::test_ac36_*`, `e2e/ops.spec.ts`, drill `scripts/drill.py` | ✅ Notifications are built but not sent until a channel is chosen |
| AC-43 | Event outcome settlement: a company 8-K confirms closing, with public-confirmation and legal-effective times kept separately; no milestone by the deadline means no confirmation; conflicting official sources go to manual review | `test_event_outcome.py::test_ac43_*` | ✅ |
| AC-44 | Regulatory clearance alone never settles "closing confirmed"; the page shows clearance and closing as two milestones | `test_event_outcome.py::test_ac44_*`, `e2e/events.spec.ts` | ✅ |
| AC-45 | Conditional forecast: condition not met → `not_triggered`, outside the hit-rate denominator, `trigger_rate` counts it; met → starts at the first sync quote after the trigger | `test_event_outcome.py::test_ac45_*`, `e2e/events.spec.ts` | ✅ |
| AC-46 | Macro first releases: a CPI replay reads the first release (ALFRED vintage), not the revision; revisions are new rows; reading a later vintage raises | `test_macro.py::test_ac46_*` | ✅ ⏳ Live polling needs `FRED_API_KEY` |
| AC-47 | Court dockets: new entries are deduplicated; orders and verdicts give milestone candidates that need review; an unreachable source is `source_down`, not "no news" | `test_dockets.py::test_ac47_*`, `e2e/milestones.spec.ts` | ✅ ⏳ Live polling needs `COURTLISTENER_API_TOKEN` |
| AC-48 | Form 4: only open-market, non-10b5-1 P/S trades enter evidence and features; `filed_at` is the EDGAR acceptance time. The expectation revision chain is retrievable as of a time | `test_insider_expectations.py::test_ac48_*` | ✅ ⏳ Consensus data needs D-16 |
| AC-49 (P2) | Feed outage → the monitor card shows "数据质量：陈旧" and "最近有效 hh:mm ET"; snapshots past `valid_until` show "已过期"; revised forecasts are greyed out with a link to the new version (screenshots) | `e2e/validity.spec.ts`, `test_validity.py` (incl. reading through RLS) | ✅ |
| AC-50 | One export-control event: the chip company (semiconductor template) gets "收入敞口", the bank test company (bank template) gets "无直接敞口"; the test company is never in the first-release list or scoring | `test_cross_industry.py::test_ac50_*` | ✅ |
| AC-54 | A full live day: the four pilots publish on time in all 6 slots (p95 ≤ slot + 90 s); a late slot is `slot_missed` with an alert; at 11:30 the stock page shows the 10:00 forecast's two curves, its result and the day's accuracy, with a table view and screenshots | `test_live_slots.py`, `e2e/fva.spec.ts` | ✅ |
| AC-58 | Step-bar numbers equal `collection_runs.counts`; filtering ① by channel, category or disposition matches the matrix; a ② citation jumps to its item, highlighted; restricted items show a placeholder only; a 500+ item list pages correctly, including at 390 px | `e2e/steps.spec.ts`, `lib/collection.test.ts` | ✅ |
| AC-59 | A link tagged only "客户需求" gets "供应链" added (≥ 0.6) in `final_categories`; text without a link is `unverified`; identical content is `duplicate` with the right `duplicate_of_item_id`; the same user and URL return the original submission | `test_submissions.py`, `lib/submissions.test.ts`, `e2e/submissions.spec.ts` | ✅ |
| AC-60 | A media link traced to the company 8-K is `verified_primary`, and `missed_by_system = true` when the original predates our last run and was not collected; a 404 is `fetch_failed`; suspected non-public material is `rejected_restricted` and cannot continue; a user item's `available_at` is the submission time (invisible before it in replay) | `test_submissions.py`, `e2e/submissions.spec.ts` | ✅ ⏳ Live link fetching runs only when the worker is deployed |
| AC-61 | "继续分析" gives `mode = supplement` without re-fetching covered sources (request log), p95 ≤ 30 s; a new analysis version superseding the original and new `user_supplement` forecasts (`is_primary = false`); originals and slot forecasts unchanged; unverified items only in reasoning gaps, never in features; only the submitter and researchers see results until verified; a repeat within 2 minutes returns the same run | `test_submissions.py::test_ac61_supplement_run`, `test_phase2_acceptance.py::test_ac61_*`, `e2e/submissions.spec.ts` | ✅ |

### Phase 1 criteria finished on screen in Phase 2

| AC | Screen part | Tests | Status |
|---|---|---|---|
| AC-40 | Monitor card: relative shown as "—", the absolute move kept, the summary says the benchmark is not computable | `e2e/phase1-ui.spec.ts` | ✅ |
| AC-42 | Valuation background row (② page and event page): only when the analysis has one, always with its as_of, marked "仅作背景，不进入模型"; no row without a source | `e2e/phase1-ui.spec.ts` | ✅ ⏳ No licensed valuation source until D-16; the row shown in tests is synthetic |

## Fixed during acceptance

- **AC-34 and AC-35:** two sub-clauses had no test of their own: new evidence giving new forecasts before t0, and the live p95. Both are now covered in `test_phase2_acceptance.py`. AC-61's p95 is now measured over six runs instead of one.
- **AC-40 and AC-42:** the two on-screen parts carried over from Phase 1 are done: the valuation row component and e2e checks for both.

## Still open before Phase 2 can be called done in production

1. **Real data.**
   - D-13 market-data sample and backfill: Phase 1 tasks 1.01 / 1.02.
   - Then re-run AC-17, AC-18 and AC-54 on a real feed day.
   - D-15 news licence: no licensed news source is live.
   - D-16 consensus and valuation data.
2. **Deployment.**
   - Apply migrations 0007–0012 to the Supabase project, and re-run the seed so templates v2 and the new data source reach it.
   - Set up staging and production: the deployment files exist but nothing is deployed.
   - Then time AC-35 / AC-61 on staging.
3. **Operations choices.**
   - The alert channel (Slack or email).
   - `FRED_API_KEY` and `COURTLISTENER_API_TOKEN` for live macro and docket polling.
   - Your approval of the paid company-profile drafts (onboarding stage 2).
4. **Carried from Phase 1:** 1.18 extraction review (100 documents), then the paid evaluation (AC-30); models for `regular_to_close` and `next_regular_session` (OQ-57).
5. **Not built yet, by decision:** file uploads for user submissions (no storage or virus scanner; OQ-71).
6. **Defaults adopted under your standing approval:** OQ-58 to OQ-71 in `docs/OPEN_QUESTIONS.md`.
