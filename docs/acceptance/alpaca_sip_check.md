# Alpaca SIP quotes: D-35 check against Databento XNAS.BASIC (2026-12-01)

Question: is Alpaca's consolidated (SIP) quote feed good enough as the live source, instead of Databento Plus +
Nasdaq Basic live (~$3,180/month quoted 2026-12-01)?

Method: Alpaca historical SIP quotes (free tier, read-only, paper keys), 17 symbols, six half-hour windows
(2026-11-24 and 11-25, 10:00–10:30, 12:30–13:00, 15:00–15:30 ET), turned into the same 1-second layer (last quote at
or before each second) and scored with qr-0.1; the same windows from the Databento XNAS.BASIC cbbo-1s cache scored the
same way. Sync: a t0 search every 30 s for NVDA / AMD / AVGO / MU with their peer baskets. Raw data stayed outside the
repo (vendor data, internal use only).

| | Qualifying quotes | Sync success | Lowest symbols |
|---|---|---|---|
| Alpaca SIP | **97.6 %** | **100 %** | QCOM 88.2, ADI 90.6, KLAC 91.9 |
| Databento XNAS.BASIC | 98.2 % | 100 % | ADI 91.5, QCOM 93.1 |
| D-35 threshold | 95 % | 95 % | |

Result: **passes D-35** on these windows (NVDA, AMD, AVGO, MU ≥ 99.9 %).

Limits: three hours of two days, not a full year; historical records carry only the SIP timestamp, so receipt delay
on the live WebSocket feed is not measured — measure it in the first live (shadow) days with the `delayed` flag;
Alpaca's real-time SIP needs a paid market-data subscription and its terms for company (non-personal) use must be
confirmed before use (OQ-85). No adapter written yet.
