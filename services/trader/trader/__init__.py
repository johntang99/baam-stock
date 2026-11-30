"""baam-stock trader service (Phase 7; roadmap-0.3 §3; contract-1.2 schema `trading`; DP 7.01-7.10; OQ-77).

Deployed separately from the research system and connected as database role `trader_service`: it reads the signals
the research system publishes (approved definitions only) and writes nothing outside schema `trading`.

Steps (roadmap §3.1), each switched on only by a `trading.mode_changes` row signed by a researcher and a reviewer:
  off         nothing happens (the default: no row means off)
  alerts_7a   reminders only; people place orders themselves
  confirm_7b  order drafts; each is sent only after a person confirms it
  auto_7c     orders within the signed risk limits are sent automatically
Real orders are OFF: only the paper broker exists in this repository. A `real` account additionally needs a signed
mode change with real_orders = true, the TRADER_REAL_ORDERS environment flag set by a person on the trader host and a
real BrokerAdapter — there is no code path that turns any of these on.
Risk limits, the whitelist, session / halt checks and data preconditions are enforced here, independently of the
research system; the kill switch (manual and automatic) stops new orders until a person resumes; a daily
reconciliation against the broker stops the next day on any mismatch; every step is in an append-only hash chain.
"""
