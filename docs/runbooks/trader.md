# Trader service runbook (Phase 7; roadmap-0.3 §3.2; DP 7.10)

The trader service (`services/trader/`) runs separately from the research system and connects as role `trader_service`
(`TRADER_DATABASE_URL`). It only reads published signals and writes schema `trading`. **Real orders are off**: no real
broker adapter exists in this repository, and turning one on needs a `real` account, a mode change signed by a
researcher and a reviewer with `real_orders`, and `TRADER_REAL_ORDERS=1` set by a person on the trader host. Never in a
repository, CI or a developer machine.

| Situation | What happens automatically | What a person does |
|---|---|---|
| Stop now | — | `trader kill --account ACCT --actor NAME --reason "…" [--flatten]`: open orders are cancelled at the broker and here; no new orders |
| Day's loss ≥ `max_daily_loss` | kill switch (`daily_loss`) | Review positions and fills; `trader resume … --note` only after deciding |
| `max_consecutive_rejects` broker rejects | kill switch (`consecutive_rejects`) | Check the broker's reject reasons / account status; resume with a note |
| Broker connection lost | kill switch (`broker_disconnect`); reconnecting does **not** resume | Confirm the broker state, reconcile, then resume |
| Reconciliation mismatch after the close | kill switch (`reconciliation_mismatch`): no automatic trading the next day | Find the difference (missed fill, manual trade, corporate action), fix the record, resume |
| Data preconditions (stale daily bar, data quality, model not live, drift alert) | new positions paused; exits continue | Fix the data / model issue in the research system; nothing to resume |
| 7b order drafts | wait for a person | `trader confirm --order ORD --actor NAME` or `trader reject …`; undecided drafts expire at the cutoff |

Changing a mode (7a → 7b → 7c) or risk limits: `trader mode` / `trader limits` with `--actor` (researcher),
`--approved-by` (reviewer, a different person) and `--signoff` (reference to the written sign-off). The database refuses
a single person or an empty sign-off — except the shadow-phase solo review below. Every step is in `trading.audit_events`; `trader verify-audit` checks the hash
chain.

**Solo review (shadow phase, paper accounts only; contract-1.3, OQ-82).** With no second person, one person may
`trader solo-request --account ACCT --actor NAME --kind mode --set alerts_7a --note "…"` (or `--kind limits
--limits-json '{…}'`) and, 24 hours or more later, `trader solo-confirm --request ssr_… --actor NAME --note "…"`.
The change is recorded as solo (`signoff_ref solo:ssr_…`, note "solo review: …"). The database refuses it on a real
account, with real orders, before 24 hours, with different content, or twice. Models and signal definitions work the
same way in the research system: the submitter may approve after 24 hours (`solo_reviews`). A real account skips any
signal whose definition or input model was approved solo, so real money still needs a second person.

Drill (before going live and every quarter, on a **paper** account): `trader.ops.drill` runs manual stop → no new
orders → disconnect stops → reconnect does not resume → a person resumes, and writes the result to the audit chain.
