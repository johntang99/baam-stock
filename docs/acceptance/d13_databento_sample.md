# D-13 vendor sample: Databento (DP 1.01, 1.02)

Date: 2026-11-30. Plan: Databento Standard (live licence not activated). Sample bought with the user's approval
(estimate $0.86, cap $2; list prices, possibly covered by the plan). The data is **real vendor data** and is
for internal use only. It lives in `data/databento/` (git-ignored) and is never committed or redistributed.

How to re-run:
```bash
uv run python scripts/databento_inspect.py --json data/databento/inspect.json   # free: datasets, ranges, cost estimates
uv run python scripts/databento_sample.py --dry-run                              # free: re-estimate the bundle
uv run python scripts/databento_sample.py --max-usd 2                            # spends credits; needs approval
uv run python scripts/databento_to_fixture.py data/databento/raw/cbbo1s_xnasbasic.dbn.zst data/databento/cbbo1s_xnasbasic.parquet --status data/databento/raw/status_xnas.dbn.zst
uv run python scripts/validate_sample.py --fixture data/databento/cbbo1s_xnasbasic.parquet
```

## Sample

17 symbols: NVDA, AMD, AVGO, MU, TSM, MRVL, INTC, QCOM, TXN, ADI, AMAT, LRCX, KLAC, SOXX, SMH, QQQ, SPY.

| File | Dataset / schema | Period |
|---|---|---|
| 1-second best bid/ask | XNAS.BASIC `cbbo-1s` (combined across Nasdaq's venues) | 2026-11-24, 25 |
| 1-second best bid/ask | EQUS.MINI `bbo-1s` | 2026-11-24, 25 |
| Minute bars | EQUS.MINI `ohlcv-1m` | 2026-10-27 → 11-25 |
| Official open / close (closing cross) | XNAS.ITCH, XNYS.PILLAR (TSM), ARCX.PILLAR (SPY) `statistics` | 2018-05-01 → 2026-11-25 |
| Daily bars | EQUS.SUMMARY `ohlcv-1d` (consolidated); XNAS.ITCH `ohlcv-1d` | 2024-07-01 → / 2018-05-01 → |
| Trading status, instrument definitions | XNAS.ITCH `status`, `definition` | 2026-11-24, 25 |

## Results

**1-second quotes (D-35 thresholds, `validate_sample.py`, rules qr-0.1):**

| Source | Coverage | Qualifying quotes (≥ 95 %) | Peer-basket sync (≥ 95 %) | Result |
|---|---|---|---|---|
| XNAS.BASIC cbbo-1s | 100 % all 17 | **97.8 %** (pilots 99.95–99.996 %; lowest QCOM 94.2 %, ADI 93.8 % — wide spreads) | **99.1 %** | ✅ PASS |
| EQUS.MINI bbo-1s | 100 % | 47.4 % (stale and wide quotes) | 0.3 % | ❌ FAIL |

**Official closes:** the listing exchange's closing-cross price (`stat_type` 11) with its timestamp, plus the
opening cross (`stat_type` 1), for every session since 2018-05-01: 2,156 sessions per symbol (NVDA on
2026-11-25: 149.30 at 16:00:00.46 ET). EQUS.SUMMARY daily closes equal these official closes on all 9,075
overlapping rows (from 2024-07). The single-exchange XNAS.ITCH daily close matches only 7.2 % of rows, so it is
**not** a close source.

**Halts:** the two sample days had no halts. The status file only shows session transitions, so halt / LULD
handling is untested on real data. It needs a day with a known halt (to do).

**Vendor quality flags:** Databento marks a few days as "degraded" (for example 2018-05-01, 2021-07-07,
2021-10-26, 2025-12-15, 2026-01-12, 2026-08-31). Record them as data-quality flags; don't drop them silently.

## What this does not yet show

- **Live latency** (quote → buffer p95 < 1 s): historical records are already sampled to the second. This needs
  the live feed, which needs the live licence (professional or commercial use: confirm with Databento first).
- **Daily history ≥ 10 years:** the data starts 2018-05-01 (about 8.6 years). 2016 to April 2018 needs a top-up or a
  decision to accept 8.6 years (OQ-78).
- **Splits and dividends:** not in these datasets; still needed for adjusted returns (OQ-78).
- **News time** (`news_time_known_pct`): D-15, not market data.

## Connection (2026-11-30, OQ-79)

`MARKETDATA_PROVIDER=databento` reads the local cache (`uv run sr databento build`). On the real sample:
- The cache's 1-second layer gives the same D-35 result (97.8 % / 99.1 %, PASS).
- `sr databento load-daily` (scratch database) loaded 31,956 daily bars for 15 securities (2018-05-01 → 2026-11-25).
  A reload changed nothing. Refused: KLAC (2026-06-12) and SOXX (2026-11-05), unverified jumps. SMH has 200
  missing closes from before its listing move.
- With KLAC loaded under an *assumed* 10:1 ratio (diagnostic in the scratch database only, not a confirmation), a
  close_5d dataset built 8,348 real rows (train 2018-07 → 2023-11, holdout 2024-11 → 2026-11) and a model trained.
- Not yet possible: the Phase 1 intraday run needs trained intraday models, so it needs months of 1-second and
  minute history. Free estimates: 1 year of XNAS.BASIC cbbo-1s ≈ $39.71 list (Standard may include 1 year of L1);
  minute bars 2024-07 → ≈ $4.87.

## One year of 1-second quotes (2026-11-30)

Bought with the user's approval: XNAS.BASIC `cbbo-1s` + `status`, 17 symbols, 2025-11-26 → 2026-11-25, **$39.94**
(13 monthly requests, each re-estimated and capped). 3.9 GB of raw files. The cache is built per session
(`data/databento/cache/quotes_1s/<date>.parquet`, 251 sessions, about 100 M one-second rows). Streaming build peak
memory: 1.5 GB. Databento flags 2025-12-15, 2026-01-12 and 2026-08-31 as degraded.

D-35 on every session (`uv run python scripts/databento_validate_days.py`, sync probe every 300 s):

| | Result |
|---|---|
| Mean qualifying quotes | **98.1 %** (≥ 95 %) ✅ |
| Mean peer-basket sync | **98.6 %** (≥ 95 %) ✅ |
| Sessions below 95 % | qualifying: 2025-12-26 (94.7 %, holiday-thin), 2026-11-19 (92.7 %); sync: 2026-02-13, 2026-04-06 (94.9 %) |
| Pilots | NVDA 99.99 %, AMD 99.92 %, AVGO 99.94 %, MU 99.97 % |
| Weakest | KLAC 85.4 % (74.2 % before 2026-06-12, 98.4 % after: consistent with a split, not yet confirmed), ADI 93.8 % (wide spreads) |

This meets DP 1.01's "second-level history ≥ 1 year". Still open: minute history ≥ 3 years, live latency, and the
KLAC / SOXX jumps.
