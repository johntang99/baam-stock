# Phase 6 acceptance — coding (DP 6.10)

Date: 2026-11-30 · contract-1.1 · roadmap-0.3 · commit at sign-off: see `git log` (this file's commit)

**Result: every Phase 6 coding criterion (AC-69 to AC-76) passes on synthetic data.** This records the *coding* part of roadmap-0.3 §0A ("第 1 个月：全部代码完成并通过测试").

It is **not** the gate for *switching Phase 6 on*. That still needs everything in roadmap §2.2:
- the input targets live, with slices that passed;
- a cost-inclusive out-of-sample backtest of at least 6 months on **real** data;
- 3 months of paper trading without significant deviation from the backtest;
- signatures from a researcher and a reviewer.

Paper trading is off (`config/signals.yaml paper_enabled: false`), and nothing in the code turns it on.

**The research system sends no orders.** Approval only allows Phase 7 step 7a (reminders). Real orders belong to the separate trader service and are off by default.

All data used is synthetic (虚构). The example definition's parameters are synthetic too; real parameters are set after backtests on real data (roadmap §0A.7). Its passing backtest comes from the deliberately strong planted signal of the synthetic daily bars. The same rules on bars without that signal only pay costs and fail the gate.

How to re-run: `TEST_DATABASE_URL=postgresql://… make check`. The Phase 6 tests are `services/py/tests/test_signals.py` and `apps/web/e2e/signals.spec.ts`.

Status key:
- ✅ passes in the test suite.
- ⏳ means the mechanism passes but the criterion also needs a real-world run that is blocked.

| AC | What it checks | Tests | Status |
|---|---|---|---|
| AC-69 | All six elements are required. `close_20d` is refused by the code and by the database. Pinned models must belong to the chosen target. Definitions are frozen; a change is a new version that names the one it replaces | `test_signals.py::test_ac69_*` (2) | ✅ |
| AC-70 | Costs are charged per leg (commission, half spread, slippage; fees on sells; both legs when hedged; borrow on the short leg per day). A book with zero relative return only pays costs | `test_signals.py::test_ac70_*` | ✅ ⏳ The half spread needs NBBO history (D-13) |
| AC-71 | Each walk-forward fold is trained only on windows ended before its first forecast. Changing data after a fold starts never changes that fold's forecasts. There are ≥ 126 out-of-sample sessions | `test_signals.py::test_ac71_*` | ✅ |
| AC-72 | Gate signal-0.1: <br>• a real edge passes; <br>• no edge fails (`excess_return_ci_lower_not_above_0`); <br>• dearer markets eat the edge; <br>• drawdown, capacity and out-of-sample length failures are each listed | `test_signals.py::test_ac72_*` | ✅ ⏳ Needs a backtest on real data |
| AC-73 | Paper book: <br>• one signal per security per session, each naming its 16:30 forecast; <br>• entry orders fill at the next official close (price and time match the daily bar); <br>• positions close by stop / take / holding limit; <br>• daily performance is recorded; <br>• re-running a session adds nothing, and forecasts and settlements are untouched | `test_signals.py::test_ac73_ac75_*` | ✅ |
| AC-74 | Invalidation: a drift alert, data-quality downgrade, new event or a pinned model that is no longer live → no new entries, each with its reason. A model that is no longer live closes existing positions as invalidated | `test_signals.py::test_ac69_rules_*`, `::test_ac74_ac75_*` | ✅ |
| AC-75 | Approval: <br>• no submission without a passing backtest, ≥ 63 paper sessions, a latest `ok` deviation check and live pinned models; <br>• the submitter cannot approve; <br>• every step is audited; <br>• a model change requires a new definition, which restarts the paper clock | `test_signals.py::test_ac73_ac75_*`, `::test_ac74_ac75_*` | ✅ |
| AC-76 | `signals.paper_enabled` is off by default: nothing is queued, and the job, the paper commands and `start_paper` refuse. There is no automatic switch-on, and approval creates no order | `test_signals.py::test_ac76_*`, `::test_ac73_ac75_*` | ✅ |

## Still open before Phase 6 can be switched on

1. **Real data and models.**
   - D-13: daily history and NBBO for the half spread.
   - A `close_1d` / `close_5d` model that passes horizon-0.1 and is live (Phase 5 gate).
   - A cost-inclusive backtest of the real definition on that data.
2. **Live clock** (roadmap §0A.2 ③). A person sets `paper_enabled: true` and starts the paper book in month 2. Paper trading then runs for 3 months, with model and signal versions frozen, followed by the month-4 review and signatures.
3. **Not built, by decision (OQ-76):**
   - intraday signals on `regular_60m` (they need an intraday execution model and the Pattern Day Trader question);
   - the downside-risk overlay (waits for its own build prompt).
4. **Next:** Phase 7 — `services/trader/`, the `trading` schema, a paper `BrokerAdapter`, risk limits, reconciliation, audit and the kill switch. Real orders are off by default, and its contract increment needs your OK.
