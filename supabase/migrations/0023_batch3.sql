-- 0023 · contract-1.6: a third batch of covered stocks (OQ-92; user approved 2026-12-04).
-- Append only: coverage_tier gains 'batch3' (AAPL, AMZN, TSLA: daily shadow forecasts against the new megacap_peer_v1
-- basket). No column, enum value or function changes meaning. Intraday runs, refreshes and user submissions still
-- accept pilot / batch2 only (0007, 0012), and onboarding target tiers are unchanged (0008): the third batch has no
-- intraday data. The securities, basket and identifiers come with the seed (scripts/gen_seed.py).

alter type coverage_tier add value if not exists 'batch3';
