"""Phase 6 · backtests with costs (roadmap-0.3 §2.2; contract-1.1; DP 6.04-6.05; OQ-76).

- costs: the cost model (commission, fees, half spread, slippage, borrow) per leg;
- walkforward: out-of-sample forecasts from models retrained on data known before each fold;
- engine: the same signal rules on daily official closes, positions entered / exited market-on-close, P&L relative
  to the peer basket (= excess over holding the basket), equity, drawdown, turnover, capacity;
- run: one immutable backtest_runs row with its trades, daily performance and the signal-0.1 gate.
"""
