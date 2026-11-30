# Phase 5 acceptance — coding (DP 5.10)

Date: 2026-11-30 · contract-1.0 · roadmap-0.3 · commit at sign-off: see `git log` (this file's commit)

**Result: every Phase 5 coding criterion (AC-62 to AC-68) passes on synthetic data.** This records the *coding* part of roadmap-0.3 §0A ("第 1 个月：全部代码完成并通过测试").

It is **not** the gate for *switching Phase 5 on*. That still needs everything in roadmap §1.2:
- Phase 3 run on real cases;
- a short-horizon model live for 60 sessions without rollback;
- ≥ 10 years of real daily bars with corporate actions;
- the horizon gate on real data: ≥ 2-year holdout and ≥ 3 months of shadow.

The 16:30 horizon slot is off (`config/horizon.yaml enabled: false`), and nothing in the code turns it on.

All data used is synthetic (虚构). The synthetic daily bars contain a deliberately strong mean-reverting component, so the end-to-end test passes the gate deterministically. A realistic weak signal produces a CI that includes 0, and the gate refuses it (AC-66).

How to re-run: `TEST_DATABASE_URL=postgresql://… make check`. The Phase 5 tests are `services/py/tests/test_horizon.py` and `apps/web/e2e/horizon.spec.ts`.

Status key:
- ✅ passes in the test suite.
- ⏳ means the mechanism passes but the criterion also needs a real-world run that is blocked.

| AC | What it checks | Tests | Status |
|---|---|---|---|
| AC-62 | A forecast published at 16:30 runs from the next official close to the k-th close after it. Holidays and half days follow the calendar. Sigma-h refuses windows that ended after as_of | `test_horizon.py::test_ac62_*`, `::test_sigma_features_and_fundamentals_refuse_lookahead` | ✅ |
| AC-63 | A 2-for-1 split inside a window settles the same as without the split (it is not a drop), and the raw close is kept. Bar corrections are new versions, and an as_of read sees the version of that time | `test_horizon.py::test_ac63_*`, `::test_daily_bars_are_append_only_with_corrections`, `::test_ac68_*` (settlement through a split) | ✅ ⏳ Real factors need the D-13 daily history |
| AC-64 | A filing is not usable by the 16:30 forecast of its filing day, only from the next day. A later different value is a restatement row; a comparative figure with the same value is not stored twice | `test_horizon.py::test_ac64_fundamentals_are_point_in_time` | ✅ ⏳ Live SEC polling needs `SEC_EDGAR_USER_AGENT` and the CIK mapping |
| AC-65 | The holdout is exactly 504 sessions. There is an embargo of k + 1 sessions before each later split. Primary rows are non-overlapping (every k sessions) and bootstrap blocks are calendar months. Data after D never changes D's features | `test_horizon.py::test_ac65_*`, `::test_sigma_features_and_fundamentals_refuse_lookahead` | ✅ |
| AC-66 | Gate horizon-0.1: <br>• holdout < 504 → `holdout_sessions_lt_504`; <br>• shadow < 63 sessions → the database refuses the submission; <br>• < 30 independent windows → inconclusive (`close_20d` stays internal); <br>• a BSS CI lower bound ≤ 0 → fail | `test_horizon.py::test_ac66_horizon_gate_rules`, `::test_shadow_and_submission_need_three_months` | ✅ |
| AC-67 | `horizon.enabled` is off by default: nothing is queued, and the job and the CLI refuse to publish. There is no automatic switch-on. Forecasts from unapproved models are internal only | `test_horizon.py::test_ac67_*`, `::test_ac68_*` (display tier), `e2e/horizon.spec.ts` | ✅ |
| AC-68 | End to end on ≥ 10 years of synthetic daily bars: dataset → train → holdout evaluation (gate passes) → 16:30 forecast → shadow → settlement with a split in the window. Published forecasts and settlements cannot be changed | `test_horizon.py::test_ac68_dataset_train_evaluate_publish_settle`, `::test_shadow_and_submission_need_three_months` | ✅ |

## Still open before Phase 5 can be switched on

1. **Real data.**
   - D-13: ≥ 10 years of daily bars with split and dividend factors (the calendar is loaded from 2016-01-04).
   - Historical peer-basket definitions: only basket v1, from 2026-11-26, exists, so datasets use today's basket for all history (OQ-75).
   - The CIK mapping for the SEC companyfacts fetch.
2. **Live clocks** (roadmap §0A.2–0A.3).
   - A short-horizon model live for 60 sessions without rollback.
   - `close_1d` / `close_5d` in shadow for 3 months (≥ 63 settled sessions).
   - Model versions frozen during that period.
   - Then the month-4 review and sign-off.
3. **Switching on:** a person sets `enabled: true` in `config/horizon.yaml` after the review. sched-0.2 is recorded as effective from 2027-01-04 (roadmap month 2).
4. **Not in Phase 5:**
   - Valuation features wait for D-16.
   - `close_20d` never feeds signals.
   - Phase 6 (signals, backtest with costs, paper trading) and Phase 7 (the trader service) come next, each with its own append-only contract increment.
