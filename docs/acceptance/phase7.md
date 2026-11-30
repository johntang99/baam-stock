# Phase 7 acceptance — coding (DP 7.10)

Date: 2026-11-30 · contract-1.2 · roadmap-0.3 · commit at sign-off: see `git log` (this file's commit)

**Result: every Phase 7 coding criterion (AC-77 to AC-85) passes, with a simulated (paper) broker and synthetic research data.** This records the *coding* part of roadmap-0.3 §0A ("第 1 个月：全部代码完成并通过测试").

**Real orders are off.** No real broker adapter exists; constructing one raises an error. The repository holds no broker credentials, and nothing in the code turns real orders, a trading mode or a higher limit on.

Switching anything on (7a reminders, then 7b, then 7c, then real money) still needs everything in roadmap §3.3 and §0A.6:
- the signal has passed every Phase 6 gate;
- the risk and kill-switch drill has passed on the broker's paper account;
- legal, tax, broker-terms and internal-authorisation checks are done;
- a chosen broker and a real adapter exist;
- a researcher and a reviewer have signed in writing, and a person makes the change by hand.

How to re-run: `TEST_DATABASE_URL=postgresql://… make check`. That includes `uv run pytest services/trader/tests` and the trader's mypy.

| AC | What it checks | Tests | Status |
|---|---|---|---|
| AC-77 | The trader reads published signals but cannot write any research table. Research roles cannot see `trading`. The audit trail is an append-only hash chain, and an edited row is detected | `test_trader.py::test_ac77_*` (2) | ✅ |
| AC-78 | The default mode is off (no reminder, no order). Modes and limits need two different people and a sign-off reference. `real_orders` only with a `real` account and 7b/7c — enforced by the code and the database | `::test_ac78_*` | ✅ |
| AC-79 | 7a: reminders only for approved definitions (direction, size, quantities, stop / take, reasons, forecast ids); one per signal; no orders | `::test_ac79_*` | ✅ |
| AC-80 | 7b: drafts (stock and hedge leg) wait for a person, and the system cannot confirm. Confirmed drafts are risk-checked and sent; rejected ones close; undecided ones expire at the cutoff. Fills are at the official close, and positions update | `::test_ac80_*` | ✅ |
| AC-81 | 7c and risk: orders within signed limits are sent automatically. Refused, with reasons: not whitelisted, over limits, after the cutoff, halted, no signed limits. Data preconditions (stale bar, data quality, model not live, drift) pause new positions only; exits close exactly what the entry filled | `::test_ac81_*` (2) | ✅ |
| AC-82 | A manual stop cancels open orders at the broker and here, and no new orders follow. Consecutive rejects and the day's loss stop automatically. Only a person can resume | `::test_ac82_*` | ✅ |
| AC-83 | Reconciliation: a match, then an injected broker difference gives a mismatch → the kill switch → no automatic trading the next day | `::test_ac83_*` | ✅ ⏳ Needs the broker's paper account |
| AC-84 | Drill: manual stop → no new orders → a disconnect stops trading → reconnecting does not resume → a person resumes; written to the audit chain. Drills run on paper accounts only | `::test_ac84_*` | ✅ ⏳ Repeat quarterly, and on the broker's paper account |
| AC-85 | Real orders are off: the real adapter refuses to exist; a `real` account is refused even with the environment flag set; no service code writes modes; secret-looking credentials are refused | `::test_ac85_*` | ✅ |

## Still open before any step can be switched on

1. **Broker:** choose one, open its paper account, write the real `BrokerAdapter` (behind everything above) and run the full flow on its paper account (roadmap §3.3 ④).
2. **External confirmations (you or a professional):** the broker's API terms and fees, Pattern Day Trader rules for the account type, tax treatment, and the company's internal authorisation and cash management.
3. **Upstream gates:** Phases 5 and 6 on real data (models live, the signal through its backtest and 3 months of paper trading).
4. **Deployment:** the trader runs as its own service with its own secrets, never in this repository. The remote database needs migrations 0007–0018 and a `trader_service` login with its own password.
5. **Downside-risk overlay** (roadmap §2.5): not built; it waits for its own build prompt.
