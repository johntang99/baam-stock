"""Phase 5 · mid-horizon forecasts (roadmap-0.3 §1; contract-1.0; DP 5.01-5.09; OQ-75).

close_1d / close_5d / close_20d: the security's return relative to its peer basket (D-08) from the first official
close after the forecast to the k-th official close after that, classified with a volatility-scaled threshold
(D-09 structure). Modules:
- bars: daily bars (DailyBarSource protocol, synthetic source, append-only ingest, point-in-time reads, total-return
  index from the session's split / dividend factors);
- windows: start / end sessions of a window;
- labels: relative window returns, sigma-h, classes;
- fundamentals: SEC XBRL companyfacts -> fundamental_snapshots (point in time), valuation snapshots;
- features, dataset, train, evaluate (non-overlapping windows, month blocks, horizon-0.1 gate);
- forecast / settle: the 16:30 horizon slot (behind `horizon.enabled`, default off) and settlement on official closes.
Everything reuses forecast / settle / train / eval structures through target_id and config.
"""
