"""Phase 6 · trading signals (roadmap-0.3 §2; contract-1.1; DP 6.01-6.10; OQ-76).

- rules: the six elements of a signal (entry, direction, sizing, stop / take, holding period, invalidation) as pure
  decisions on a forecast and its context;
- definitions: versioned, frozen definitions pinned to the model versions they read, and their lifecycle;
- paper: the daily paper book (signals -> market-on-close orders -> fills on the official close -> positions ->
  performance), behind `signals.paper_enabled` (default off).
Signals read forecasts and settlements; they never write them. Their results are scored separately from the
forecasts (roadmap §2.4). Nothing here sends an order to a broker (Phase 7, services/trader/).
"""
