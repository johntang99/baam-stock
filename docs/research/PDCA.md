# Forecast improvement loop (PDCA) · pdca-0.1

Adopted 2026-12-15 (user: "we need to have a practical way to improve day by day, just like PDCA"; OQ-114).
Scope: the daily-horizon forecasts (close_1d / close_5d / close_20d) and their move ranges. Research only. Nothing here
changes production without the user's go. The roadmap-0.3 observation freeze still applies: a change to a main model
restarts that horizon's clock.

## Why not "change the model every day"
One trading day is about one independent data point, because the 8 stocks move together. Tuning on daily results fits
noise and resets the observation clock. So: **check daily, experiment weekly, decide monthly.**

## The cycle

| Step | When | What | Output |
|---|---|---|---|
| Plan | Monday | Pick ONE backlog idea. Write the hypothesis, inputs, data, success rule and holdout **before** running it (in the script docstring and in the log below). | Log entry "planned" |
| Do | During the week | Test on history: fit on train / calibration / validation, touch the 2-year holdout once. If it passes, train it as a **shadow** next to the main model (needs the user's go for the server). | Script in `scripts/`, results in `data/research/` |
| Check | Daily (automatic) + Friday review | Daily: settlements, accuracy dashboard, alerts. Friday: shadows vs main vs class_frequency on the same forecasts (`sr horizon scorecard`, weekly shadow report). | One paragraph in the log |
| Act | First Monday of the month | Promote a shadow only if it beat the main model on the holdout **and** is not worse live (≥ 30 settled sessions for 1d). The user decides. Failed ideas go to the graveyard with numbers. | OQ entry + `infra/deploy.md` |

## Rules
1. One change at a time; same data, same splits, paired comparison with the current main model's inputs.
2. Success rule fixed before results: paired Brier difference < 0 with a block-bootstrap 95 % CI that excludes 0
   (horizon-0.1 style); move ranges: pinball loss and 80 % coverage.
3. The 2-year holdout is used once per idea. Short-history ideas (news since 2026-04-29) are first looks, never gate passes.
4. Paid steps (data, LLM) need an estimate and the user's OK per run.
5. Keep the graveyard: a failed idea is a result.

## Scorecard (what "better" means)
- Direction: Brier vs class_frequency per horizon (lower is better; 33/33/33 = 0.667), share right.
- Move range: share of outcomes inside p10–p90 (aim 80 %), pinball loss.
- Trader's view (user 2026-12-17: we buy or sell single stocks, so judge by the stock's own move): main-model calls
  read as buy (outperform) / sell (underperform); share where the stock itself went that way vs "always up", and
  average return per call after cost-0.1 (0.08 % round trip) vs holding. Shown on the accuracy dashboard. First
  reading (2026-12-16): 1d 34 / 64 = 53 % vs always-up 47 %, +0.07 % per call vs −0.14 % holding; 5d all buys,
  45 % = always up. Too few to judge.
- Live track: from the accuracy page (`/admin/accuracy`, dashboard artifact), ≥ 30 settled sessions before a verdict.

## Backlog (ranked by expected value / cost)

| # | Idea | Cost | Status |
|---|---|---|---|
| 1 | Flat probability from the move-range model (mv-0.1): calm day → more "flat", volatile day → less | free | Cycle 1 — **passed** 1d / 20d (holdout); live shadow since 2026-12-15 (fr-0.1) |
| 2 | News tone (Claude rates each headline for the ticker) instead of news volume | $3.65 LLM (approved $5, 2026-12-15) | Cycle 1 — failed (graveyard) |
| H | Hugo's idea: last minutes before the close → next open up / down | free (minute quotes 2018-05 → 2026-11) | Cycle 1 — failed (graveyard) |
| A | Absolute direction: forecast the stock's own up / flat / down (not vs basket), scored against "always up" and the class frequency; trade-level P&L after costs as a second check. New target ids (e.g. close_1d_abs) = contract change → user OK before it goes live; the pilot itself is a read-only script. Prior evidence is weak (Hugo's idea: next-open direction, nothing beat always-up 55 %; OQ-111) | free | backlog (user 2026-12-17), after idea 3 |
| 3 | Event-only forecasts: earnings, CPI, FOMC days modelled separately | free | backlog |
| 4 | Insider trades (Form 4) for close_20d | free | backlog |
| 5 | Analyst estimate revisions (D-16), options for all 8 | paid data | backlog (NVDA options: no gain) |

## Graveyard (tested, no gain on the holdout)
- hz-0.2 calibration variants, pooled training (OQ-98): best blend weight toward the model is 0.
- VIX inputs, hz-0.3 (OQ-89). FINRA short volume (OQ-102). News activity for move size (OQ-103). NVDA options, 10 years (OQ-108).
- Closing-minutes curve → next open (Hugo's idea, 2026-12-15): 13 chip stocks 2018–2026, no rule, curve match or logit beats "always up" (0 of 78 stock × method); 9 % of 3-month windows show > 60 % by chance.
- News tone rated by Claude (2026-12-15, 3,375 headlines): no link to the next window (1d rho −0.01), no Brier gain.
- Overnight / close-to-open move (OQ-111). News volume and news-vs-quiet moves (OQ-112).
- Works: mv-0.1 move-size ranges (OQ-100), live coverage ~81–84 %.

## Log
- **2026-12-15 Cycle 1 — Plan.** Ideas 1, 2 and H pre-registered in `scripts/flat_from_range_pilot.py`,
  `scripts/news_tone_pilot.py` and `scripts/close_curve_gap_pilot.py`. Results below when done.
- **2026-12-15 Cycle 1 — Check (idea 1, flat from move range).** `scripts/flat_from_range_pilot.py`, local real data
  2016-01 → 2026-12-04, holdout 2024-11 → 2026-12, paired Brier vs the hz-0.2 Platt main model, month-block 95 % CI.
  A_emp (flat = P(|rel| < band) from the mv-0.1 scale + calibration-split |z| distribution, out/under in the main
  model's ratio): 1d −0.0023 [−0.0046, −0.0003] **better**, 5d −0.0044 [−0.0099, +0.0010] no difference, 20d −0.0096
  [−0.0184, −0.0010] **better**. 1d flat calibration: realised flat rises 0.21 → 0.32 across A_emp deciles (main: flat
  line). Quantile-only (p10/p50/p90) variant: no gain. Small effect, 9 comparisons, 20d holdout only 177 rows.
  Results: `data/research/flat_from_range.json`.
- **2026-12-15 Cycle 1 — Check (Hugo's idea).** `scripts/close_curve_gap_pilot.py`, minute quotes 2018-05 → 2026-11,
  test 2024-01 → 2026-11. Base rate: next open above the close 55.0 %. Best: logit 54.6 % (−0.4 [−1.9, +1.3]); curve
  matching 52.5 % (worse); last-5-min rules ~49–51 %. No closing-auction imbalance data (the one known late signal).
  Results: `data/research/close_curve_gap.json`.
- **2026-12-15 Cycle 1 — Check (idea 2, news tone).** `scripts/news_tone_pilot.py`; Claude (claude-opus-5-5, tone-0.1,
  effort low) rated 3,375 Alpaca headlines 2026-04-29 → 12-04 for $3.65 (tone 0: 51 %, +1: 32 %, −1: 12 %, ±2: 5 %;
  material 54 %). Tone vs next window: 1d rho −0.012 [−0.067, +0.046], 5d −0.060 [−0.121, +0.006]. Second stage on
  the main log-odds, test 2026-08-17 → 12-02: 1d + tone +0.0054 [−0.0008, +0.0120], 5d −0.0040 [−0.0194, +0.0109]:
  no difference. Results: `data/research/news_tone.json`.
- **2026-12-15 Cycle 1 — Act (proposed).** Idea 1 passed: build A_emp (flat from the move range) as a SHADOW for
  close_1d and close_20d (code + model artifact storing the calibration |z| distribution; server needs the user's go).
  Ideas 2 and H: graveyard. Next Plan (Cycle 2): idea 3, event-only forecasts.
- **2026-12-15 Cycle 1 — Act.** User: "yes, run idea 1". fr-0.1 shadows live for close_1d / close_20d from the 16:30 run
  of 2026-12-15 (`infra/deploy.md`). Promotion review after ≥ 30 settled sessions next to the main model.
- **2026-12-17 — Plan (backlog).** User: in practice we trade single stocks, so judge by the stock's own move. Added the
  trader's view to the scorecard and the dashboard, and idea A (absolute-direction target) to the backlog after
  idea 3. Pre-registration when it is picked: holdout 2024-11 → 2026-12, paired Brier vs class frequency and vs
  "always up", month-block 95 % CI; pass = CI below 0 for 1d or 5d, and positive mean net return per call after
  cost-0.1 with its CI above 0.
