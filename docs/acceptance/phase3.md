# Phase 3 acceptance (DP 3.14)

Date: 2026-11-30 · contract-0.7.9 · roadmap-0.3 · commit at sign-off: see `git log` (this file's commit)

**Result: every Phase 3 acceptance criterion passes on synthetic data.**
- Models were trained on synthetic datasets.
- "Shadow" and "live" sessions are synthetic forecasts settled through the real settlement code.
- Approvals, rollbacks, visibility levels and accounts went through the real database functions and row policies, on a temporary Postgres.

No real market data, deployed environment or real account was involved. What is still needed before Phase 3 counts as done in production is listed at the end. All data used is synthetic (虚构).

How to re-run:
- `TEST_DATABASE_URL=postgresql://… make check` runs:
  - ruff and mypy;
  - 702 Python tests and 27 web unit tests;
  - 70 browser tests (desktop + 390 px);
  - the contract checks and the Next.js build.
- `scripts/db_replay.sh <url>` replays migrations 0001–0015 and the seed on a fresh database, then runs the SQL assertions (the CI `migrations` job).
- The Phase 3 clauses no earlier test covered on their own are in `services/py/tests/test_phase3_acceptance.py`.

Status key:
- ✅ passes in the test suite.
- ⏳ means the mechanism passes but the criterion also needs a real-world run that is blocked.

| AC | What it checks | Tests | Status |
|---|---|---|---|
| AC-19 | The S3 §8.4 fictional case (200 eligible, comparator 180, candidate 100): `gate_result = fail`, and the coverage drop is listed among the failed conditions. The page shows common coverage, the conditions in words, calibration and confusion | `test_training_admin.py::test_ac19_fictional_case_fails_and_lists_the_coverage_drop`, `e2e/admin.spec.ts` (AC-19) | ✅ |
| AC-20 | A shadow forecast is made at the same point as the live one. It is not in the score table before its window ends and is settled. Fewer than 20 settled shadow sessions → the database refuses the submission; at 20 it is accepted | `test_training_admin.py::test_ac20_shadow_forecast_same_point_hidden_until_settled`, `::test_ac20_ac22_approve_then_rollback_after_injected_regression`, `e2e/admin.spec.ts` (shadow progress) | ✅ ⏳ 20 real shadow sessions need a live feed (D-13) |
| AC-21 | The company layer improves on training but degrades on the holdout. The gate fails (`company_offset_holdout_not_improved`). It can be neither submitted nor approved, and the live deployment is unchanged | `test_training_admin.py::test_ac21_company_layer_improves_in_training_but_fails_the_gate`, `test_phase3_acceptance.py::test_ac21_failing_company_layer_keeps_the_live_deployment` | ✅ |
| AC-22 | A regression is injected after launch, which opens a `gate_regression` alert; nothing rolls back on its own. A reviewer rolls back and the previous model is live again. Published forecasts keep their original `model_version_id` | `test_training_admin.py::test_ac20_ac22_approve_then_rollback_after_injected_regression`, `e2e/admin.spec.ts` (AC-20..22 page side) | ✅ |
| AC-28 (P3) | The evaluation overview for `regular_60m_move` shows `interval_coverage` and `interval_width` together. When coverage passes but the interval is > 20 % wider than `har_vol`, it is marked "区间过宽" | `test_training_admin.py::test_move_comparison_reports_width_and_flags_too_wide`, `e2e/admin.spec.ts` (AC-28 P3) | ✅ |
| AC-31 | A `selected_v1` account reads evidence, the current explanation, scenarios and `regular_60m_move`. It never reads direction probabilities, and v2 accounts read them only on passing slices. These are row-level-security tests. Levels open only up to a passing assessment, and accounts are invitation only | `test_access_audience.py` (all), `test_phase3_acceptance.py::test_ac31_v1_reads_evidence_explanation_and_scenarios`, `e2e/backoffice.spec.ts` | ✅ ⏳ No model has passed v1/v2 on real data; D-33 thresholds still "proposed" |
| AC-33 | TSM (and MRVL) go from `training` to `active`: `market_sector_only`; the company offset stays off unless it improves; no submission before 20 shadow sessions for the new security; the security then appears on the monitor page | `test_onboarding_training.py::test_ac33_new_company_training_to_active` (TSM, MRVL), `e2e/onboarding.spec.ts` | ✅ ⏳ Real onboarding needs D-13 history |
| — | Two companies hit by the same macro shock minutes apart → `n_event_clusters` counts 1 | `test_training_admin.py::test_macro_shock_minutes_apart_counts_one_cluster` | ✅ |
| AC-55 | The 10:00 slot is made systematically too confident in the fixture. Then: <br>• the calibration curve by slot shows the deviation, and the residual groups single out `s1000`; <br>• the last 20 sessions' Brier is worse with a CI that excludes 0, which opens a `drift` alert; <br>• the refitted calibration becomes a new `calibration_version` in shadow only — it cannot be approved or submitted directly, and the live deployment is unchanged; <br>• published forecasts and settlements are unchanged (hash before / after) | `test_back_office.py::test_ac55_*`, `::test_recalibration_reads_nothing_after_as_of`, `test_phase3_acceptance.py::test_ac55_recalibration_cannot_skip_shadow`, `e2e/backoffice.spec.ts` (AC-55) | ✅ |

### Other Phase 3 work checked here

| Area | Tests | Status |
|---|---|---|
| Dataset diffs, candidate families, three parameter layers (3.01–3.03) | `test_training_admin.py` (dataset diff, event features look-ahead, candidates, company offsets) | ✅ |
| Large-error review queue and cause tags (3.11, MEMO E-6) | `test_back_office.py::test_review_queue_and_tags`, `e2e/backoffice.spec.ts` | ✅ |
| Compliance checks and audit (3.13) | `test_compliance.py`, `e2e/backoffice.spec.ts` (审计与合规) | ✅ |
| Time guard: every new time-dependent function refuses or ignores data after `as_of` | `test_access_audience.py::test_assessment_refuses_rows_after_as_of`, `test_back_office.py::test_recalibration_reads_nothing_after_as_of`, `test_training_admin.py::test_event_features_refuse_lookahead_and_are_point_in_time` | ✅ |

## Fixed during acceptance

- **AC-21:** the earlier test ran with nothing deployed. The new test has a model live first, then checks that the failing candidate can be neither submitted nor approved and that the active deployment row is byte-for-byte the same.
- **AC-31:** the earlier test covered snapshots and forecasts. The new test also reads public evidence (restricted evidence is not visible), the analysis's explanation and scenarios, and a scenario-tier forecast as a v1 account.
- **AC-55:** the new test checks that the recalibration candidate cannot skip shadow: approval refuses it, and a submission fails even with a passing evaluation (`shadow_days_lt_20`).
- **AC-28 (P3):** the page side had no test. The fixture now has a `regular_60m_move` evaluation that is 26.6 % wider than `har_vol`, and the evaluation page shows coverage, width and "区间过宽" (`e2e/admin.spec.ts`).

## Still open before Phase 3 can be called done in production

1. **Real data.**
   - The D-13 market-data sample and ≥ 10 years of daily history.
   - Then: real datasets, training, a ≥ 60-session holdout and ≥ 20 live shadow sessions for each candidate.
   - Real onboarding of TSM / MRVL.
   - Until then no model has passed a gate or a visibility level on real data, and every forecast stays internal.
2. **Decisions.**
   - D-21: onboarding has no non-inferiority rule (OQ-73).
   - D-33: the v1 / v2 thresholds are MP §12's and still "proposed" (OQ-74).
3. **Deployment.**
   - Apply migrations 0007–0015 and the seed to the Supabase project.
   - Set up staging and production.
   - Set `SUPABASE_SERVICE_ROLE_KEY` on the web server so invitations can be accepted. Sending invitation e-mails is not built; it is outward-facing and needs your decision.
4. **Operations choices.** These carry over from Phase 2: the alert channel (drift, compliance and regression alerts are recorded but not sent), plus `FRED_API_KEY` and `COURTLISTENER_API_TOKEN`.
5. **Carried from Phase 1.** The 1.18 extraction review (100 documents), then the paid evaluation (AC-30). Models for `regular_to_close` and `next_regular_session`, so v3 has nothing to open yet.
6. **Defaults adopted under your standing approval:** OQ-72 to OQ-74 in `docs/OPEN_QUESTIONS.md`.

Next on roadmap-0.3: contract-1.0 (append only, needs your OK) → Phase 5 medium horizons (`sr/horizon/`) → Phase 6 signals, backtest with costs, paper trading → Phase 7 trader service (real orders off by default).
