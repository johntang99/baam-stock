// SYNTHETIC daily bars and peer baskets (虚构, fictional prices) for the forecast detail chart in fixture mode.
// Deterministic random walks; one dividend (AVGO) so the total-return path is exercised.
import type { BenchmarkVersions, DailyBars } from "contracts";

import type { Headline } from "./types.ts";
import type { MoveRangeRow } from "../moverange.ts";

const UNIVERSE = ["nvda", "amd", "avgo", "mu", "qcom", "txn", "intc", "adi", "mrvl", "amat", "lrcx", "klac"];
const REFERENCE = ["soxx"]; // D-08 reference ETF (stock page sector chart), not a basket member
const HOLIDAYS = new Set(["2026-09-07", "2026-11-26"]);
const START = Date.UTC(2026, 7, 3); // 2026-08-03
const LAST = "2026-12-01";

function sessions(): string[] {
  const out: string[] = [];
  for (let t = START; ; t += 86_400_000) {
    const d = new Date(t);
    const iso = d.toISOString().slice(0, 10);
    if (iso > LAST) return out;
    const wd = d.getUTCDay();
    if (wd !== 0 && wd !== 6 && !HOLIDAYS.has(iso)) out.push(iso);
  }
}

function rng(seed: number): () => number {
  let x = seed >>> 0;
  return () => {
    x = (Math.imul(x, 1664525) + 1013904223) >>> 0;
    return x / 2 ** 32;
  };
}

let cache: DailyBars[] | null = null;

export function fixtureDailyBars(): DailyBars[] {
  if (cache) return cache;
  const days = sessions();
  const out: DailyBars[] = [];
  [...UNIVERSE, ...REFERENCE].forEach((sym, k) => {
    const r = rng(1000 + k * 7919);
    let px = 80 + k * 23;
    for (const d of days) {
      const drift = sym === "nvda" ? 0.0012 : 0.0004;
      px *= 1 + drift + (r() - 0.5) * 0.04;
      const close = Math.round(px * 100) / 100;
      const closeTs = `${d}T${d < "2026-11-02" ? "20" : "21"}:00:00.000Z`; // 16:00 ET (EDT until 2026-11-01)
      const avail = new Date(Date.parse(closeTs) + 15 * 60_000).toISOString();
      out.push({
        security_id: `sec_${sym}`,
        session_date: d,
        bar_version: 1,
        open: close,
        high: close,
        low: close,
        close,
        official_close_ts: closeTs,
        volume: null,
        split_ratio: 1,
        dividend_cash: sym === "avgo" && d === "2026-09-22" ? 0.65 : 0,
        source_id: "src_fixture",
        received_at: avail,
        available_at: avail,
      });
    }
  });
  cache = out;
  return out;
}

/** bmv_semis_peer_ex_<sym>_v1: the other 11 names, equal weight (the seed's peer basket shape). */
export function fixtureBenchmark(id: string): BenchmarkVersions | null {
  const m = /^bmv_semis_peer_ex_([a-z]+)_v1$/.exec(id);
  if (!m || !UNIVERSE.includes(m[1])) return null;
  const peers = UNIVERSE.filter((s) => s !== m[1]);
  return {
    benchmark_version_id: id,
    benchmark_id: `bm_semis_peer_ex_${m[1]}`,
    version: 1,
    effective_from: "2026-11-26",
    effective_to: null,
    constituents: peers.map((s) => ({ security_id: `sec_${s}`, weight: 1 / peers.length })),
    sync_tolerance_ms: 2000,
    defined_at: "2026-11-26T00:00:00Z",
  };
}

// SYNTHETIC news headlines (虚构) for the stock page card (contract-1.7, OQ-97); one arrives after the fixture clock.
export function fixtureHeadlines(): Headline[] {
  const h = (n: number, sec: string, title: string, published: string, received: string): Headline => ({
    security_id: sec,
    doc_id: `doc_news_synthetic_${n}`,
    doc_version_id: `docv_news_synthetic_${n}_v1`,
    source_id: "src_alpaca_news",
    title,
    canonical_url: `https://news.synthetic.test/${n}`,
    source_published_at: published,
    source_published_precision: "s",
    received_at: received,
    available_at: received,
  });
  return [
    h(4, "sec_nvda", "Later headline after the fixture clock (synthetic)", "2026-12-01T15:40:00.000Z", "2026-12-01T15:41:00.000Z"),
    h(3, "sec_nvda", "Synthetic Co order lifts chip names (synthetic)", "2026-12-01T14:55:00.000Z", "2026-12-01T14:56:10.000Z"),
    h(2, "sec_nvda", "Analyst adjusts price target (synthetic)", "2026-12-01T12:01:00.000Z", "2026-12-01T12:02:00.000Z"),
    h(1, "sec_amd", "AMD product update (synthetic)", "2026-12-01T13:30:00.000Z", "2026-12-01T13:31:00.000Z"),
  ];
}

// SYNTHETIC expected-move rows (虚构) for the stock page card (OQ-106): NVDA mv-0.1 shadow ranges from two move models
// (the newer ULID is shown; ULIDs sort by time), a few settled, and one forecast published after the fixture clock.
export function fixtureMoveRanges(): MoveRangeRow[] {
  const r = (id: string, t: string, m: string, pub: string, q: [number, number, number], actual: number | null): MoveRangeRow => ({
    prediction_id: `pred_synthetic_mv_${id}`,
    target_row_id: `tgt_${t}_v1`,
    model_version_id: m,
    published_at: pub,
    target_end_at: null,
    quantiles: { p10: q[0], p50: q[1], p90: q[2] },
    reference: { p10: q[0] * 1.1, p50: 0, p90: q[2] * 1.1 },
    actual_pp: actual,
  });
  const NEW = "mdl_01M94S8FSYNTHETICMV2016";
  const OLD = "mdl_01M94CR6SYNTHETICMV2018";
  return [
    r("1d_future", "close_1d", NEW, "2026-12-01T21:30:00.000Z", [-9, 0, 9], null),
    r("1d_1130", "close_1d", NEW, "2026-11-30T21:30:00.000Z", [-2.1, 0.05, 2.3], null),
    r("1d_1127", "close_1d", NEW, "2026-11-27T18:30:00.000Z", [-1.9, 0.04, 2.0], 0.8),
    r("1d_1124", "close_1d", NEW, "2026-11-24T21:30:00.000Z", [-2.0, 0.03, 2.2], -2.6),
    r("1d_1125", "close_1d", NEW, "2026-11-25T21:30:00.000Z", [-2.2, 0.06, 2.4], 1.1),
    r("1d_old", "close_1d", OLD, "2026-11-30T21:30:00.000Z", [-2.5, 0, 2.5], null),
    r("5d_1130", "close_5d", NEW, "2026-11-30T21:30:00.000Z", [-4.6, 0.2, 5.1], null),
    r("5d_1120", "close_5d", NEW, "2026-11-20T21:30:00.000Z", [-4.4, 0.1, 4.9], 3.2),
    r("20d_1130", "close_20d", NEW, "2026-11-30T21:30:00.000Z", [-9.8, 0.5, 11.2], null),
  ];
}
