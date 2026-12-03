// Steps 1 and 2 fixtures (DP 2.26; AC-58). SYNTHETIC / fictional: a deterministic collection run per pilot security
// (NVDA has 540 items, enough for the long-list paging test) and NVDA's reasoning trace, shaped like the output of
// sr.evidence.collection_log and sr.events.reasoning. No real headlines, filings or quotes.
import type { CollectionItems, CollectionRuns, EventAnalysisVersions, ReferenceQuotes, SecurityStateSnapshots } from "contracts";

import { CATEGORY_LABEL, countsFromItems } from "../collection.ts";
import type { ReasoningView } from "./types.ts";

const WINDOW_FROM = "2026-12-01T15:15:00.000Z";
const WINDOW_TO = "2026-12-01T15:20:00.000Z";
export const POLICY_ITEM = "ci_fx_nvda_00312"; // cited by the reasoning trace; on page 7 of the unfiltered list
export const NEWS_ITEM = "ci_fx_nvda_00045";
export const RESTRICTED_ITEM = "ci_fx_nvda_00101";
export const MARKET_ITEM = "ci_fx_nvda_00000";
const POLICY_EVIDENCE = "evd_policy_demo_001_1";
const NEWS_EVIDENCE = "evd_fx_nvda_news_1";

function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function pick<T>(r: () => number, weighted: [T, number][]): T {
  const total = weighted.reduce((s, [, w]) => s + w, 0);
  let x = r() * total;
  for (const [v, w] of weighted) {
    x -= w;
    if (x < 0) return v;
  }
  return weighted[weighted.length - 1][0];
}

type Channel = CollectionItems["channel"];
type Category = CollectionItems["category"];
type Disposition = CollectionItems["disposition"];

const CHANNELS: [Channel, number][] = [
  ["news_wire", 45],
  ["filing", 12],
  ["peer_company", 12],
  ["company_ir", 6],
  ["policy", 6],
  ["insider_filing", 5],
  ["expectation", 5],
  ["macro", 4],
  ["court", 3],
];
const CATEGORY_OF: Partial<Record<Channel, Category[]>> = {
  filing: ["earnings_guidance", "management", "capital_return", "m_and_a"],
  insider_filing: ["insider_trade"],
  policy: ["policy_export"],
  court: ["litigation"],
  macro: ["macro"],
  expectation: ["analyst_rating", "earnings_guidance"],
};
const NEWSY: Category[] = ["customer_demand", "supply_chain", "product", "earnings_guidance", "policy_export", "analyst_rating", "other"];
const DISPOSITIONS: [Disposition, number][] = [
  ["kept", 30],
  ["duplicate", 30],
  ["excluded_irrelevant", 25],
  ["excluded_after_asof", 5],
  ["pending_review", 4],
  ["fetch_failed", 2],
];
const REASON: Partial<Record<Disposition, string>> = {
  excluded_irrelevant: "Mentioned only in passing (relevance below threshold)",
  excluded_after_asof: "Available after the analysis time; will be used in the next run",
  excluded_restricted: "Possible non-public material; under compliance review",
  pending_review: "Low category confidence; awaiting manual review",
  fetch_failed: "Source timed out (retries exhausted)",
};
const SOURCE: Record<Channel, string> = {
  filing: "src_sec_edgar",
  insider_filing: "src_sec_form4",
  company_ir: "src_company_ir",
  news_wire: "src_news_licensed",
  policy: "src_federal_register",
  court: "src_courtlistener",
  macro: "src_alfred",
  expectation: "src_consensus",
  market_data: "src_quotes_vendor",
  peer_company: "src_sec_edgar",
  user_submission: "src_user_submission",
};

const iso = (ms: number) => new Date(ms).toISOString();

export function collectionFixture(ticker: string, n: number): { run: CollectionRuns; items: CollectionItems[] } {
  const k = ticker.toLowerCase();
  const r = rng([...ticker].reduce((s, c) => s * 31 + c.charCodeAt(0), 7));
  const from = Date.parse(WINDOW_FROM);
  const to = Date.parse(WINDOW_TO);
  const runId = `col_${k}_20261201_152000_fx`;
  const items: CollectionItems[] = [];
  const kept: string[] = [];
  for (let i = 0; i < n; i++) {
    const id = `ci_fx_${k}_${String(i).padStart(5, "0")}`;
    let channel: Channel = pick(r, CHANNELS);
    let disposition: Disposition = pick(r, DISPOSITIONS);
    let category: Category = (CATEGORY_OF[channel] ?? NEWSY)[Math.floor(r() * (CATEGORY_OF[channel] ?? NEWSY).length)];
    let title = `${ticker} ${channel === "peer_company" ? "peer " : ""}${CATEGORY_LABEL[category]} item #${i} (fictional)`;
    let evidence: string[] = [];
    if (i === 0) {
      [channel, category, disposition] = ["market_data", "market_data", "kept"];
      title = "Market data summary: 300 quotes received, 98.7% qualifying, 99.0% synchronized (fictional)";
    } else if (id === POLICY_ITEM && ticker === "NVDA") {
      [channel, category, disposition] = ["policy", "policy_export", "kept"];
      title = "Export control rule text published: license requirements for specified advanced computing products (fictional)";
      evidence = [POLICY_EVIDENCE];
    } else if (id === NEWS_ITEM && ticker === "NVDA") {
      [channel, category, disposition] = ["news_wire", "customer_demand", "kept"];
      title = "Media report: a cloud customer adds orders (fictional; headline and locator only)";
      evidence = [NEWS_EVIDENCE];
    } else if (i % 97 === 4) {
      disposition = "excluded_restricted";
    }
    if (disposition === "duplicate" && kept.length === 0) disposition = "kept";
    const restricted = disposition === "excluded_restricted";
    const at = disposition === "excluded_after_asof" ? to + 1000 + Math.floor(r() * 60_000) : from + Math.floor(r() * (to - from));
    const published = at - Math.floor(r() * 90_000);
    items.push({
      item_id: id,
      collection_run_id: runId,
      source_id: SOURCE[channel],
      channel,
      category,
      category_confidence: Math.round((0.55 + r() * 0.45) * 100) / 100,
      title: restricted ? "[Restricted material: under compliance review, content hidden]" : title,
      snippet: restricted || channel === "news_wire" ? null : `Synthetic snippet (fictional) #${i}`,
      doc_version_id: disposition === "kept" && channel !== "market_data" ? `dv_fx_${k}_${i}` : null,
      mentions: restricted ? [] : [ticker],
      disposition,
      duplicate_of: disposition === "duplicate" ? kept[Math.floor(r() * kept.length)] : null,
      exclusion_reason: REASON[disposition] ?? null,
      relevance: Math.round(r() * 100) / 100,
      linked_event_id: evidence.length ? "evt_policy_export_demo_001" : null,
      linked_evidence_ids: evidence,
      occurred_at: null,
      source_published_at: disposition === "fetch_failed" ? null : iso(published),
      source_published_precision: disposition === "fetch_failed" ? null : "s",
      received_at: iso(at - 400),
      available_at: iso(at),
    } as CollectionItems);
    if (disposition === "kept") kept.push(id);
  }
  const polled = new Map<Channel, number>();
  for (const it of items) polled.set(it.channel, (polled.get(it.channel) ?? 0) + 1);
  const run: CollectionRuns = {
    collection_run_id: runId,
    pipeline_run_id: null,
    snapshot_id: `snap_${k}_20261201_1520`,
    security_id: `sec_${k}`,
    window_from: WINDOW_FROM,
    window_to: WINDOW_TO,
    sources_polled: [...polled].map(([channel, c]) => ({
      source_id: SOURCE[channel],
      channel,
      status: items.some((i) => i.channel === channel && i.disposition === "fetch_failed") ? "timeout" : "ok",
      items_fetched: c,
      latency_ms: 120 + c,
    })),
    counts: countsFromItems(items) as CollectionRuns["counts"],
    started_at: WINDOW_TO,
    finished_at: "2026-12-01T15:20:04.200Z",
  };
  return { run, items };
}

const QUOTES = ["rq_nvda_20261201_151500", "rq_nvda_20261201_151959"];

/** NVDA's step-2 view: one event analysis (SYNTHETIC copy of the ex82 flash analysis) with a full reasoning trace. */
export function reasoningFixture(snapshot: SecurityStateSnapshots, base: EventAnalysisVersions, items: CollectionItems[]): ReasoningView {
  const step = (n: number, kind: string, conclusion: string, inputs: Record<string, string[]>, rule: string | null = null, confidence: string | null = null) => ({
    step: n,
    kind,
    inputs: { quote_ids: [], evidence_ids: [], item_ids: [], analysis_ids: [], ...inputs },
    rule,
    conclusion,
    confidence,
  });
  const trace = [
    step(1, "market_fact", "Stock +0.61%, basket +0.39%, relative +0.22pp", { quote_ids: QUOTES }, "relative return = stock − basket", "high"),
    step(2, "evidence_fact", "Rule text published, covering license requirements for specified advanced computing products (fictional) (primary_confirmed)", { evidence_ids: [POLICY_EVIDENCE], item_ids: [POLICY_ITEM] }),
    step(3, "timing_check", "Evidence was public before the move began", { evidence_ids: [POLICY_EVIDENCE] }, "evidence public before the move began", "high"),
    step(4, "evidence_fact", "Media report that a cloud customer added orders (fictional) (media_report)", { evidence_ids: [NEWS_EVIDENCE], item_ids: [NEWS_ITEM] }),
    step(5, "timing_check", "Evidence came after the move began, so it cannot be a cause", { evidence_ids: [NEWS_EVIDENCE] }, "evidence public before the move began", "high"),
    step(6, "attribution", "Not accepted as a cause: cloud customer added orders (evidence came after the move began, or timing cannot be determined)", { evidence_ids: [NEWS_EVIDENCE] }),
    step(7, "attribution", "The license scope may cover some data center GPU shipments (pending company disclosure)", { evidence_ids: [POLICY_EVIDENCE] }),
    step(8, "counter_check", "The peer basket rose 0.39% at the same time; most of the gain is a sector-wide move", { quote_ids: QUOTES }),
    step(9, "gap", "One item is under compliance review and was not used in the analysis", { item_ids: [items.find((i) => i.disposition === "excluded_restricted")!.item_id] }),
    step(10, "gap", "Consensus data is not licensed (D-16), so the surprise vs expectations cannot be compared", {}),
    step(11, "conclusion", "Explanation status: partial", {}, null, "medium"),
  ];
  const cite = (text: string, n: number, e: string[], q: string[], it: string[] = []) => ({ text, evidence_ids: e, quote_ids: q, item_ids: it, trace_step: n });
  const analysis = {
    ...base,
    analysis_id: "eav_fx_nvda_20261201_1520",
    security_id: snapshot.security_id,
    analysis_as_of: snapshot.analysis_as_of,
    published_at: snapshot.published_at,
    market_explanation: {
      status: "partial",
      observed_facts: [cite("Absolute +0.61%, +0.22pp vs basket", 1, [], QUOTES), cite("Rule text published, covering license requirements for specified advanced computing products (fictional)", 2, [POLICY_EVIDENCE], [], [POLICY_ITEM])],
      possible_drivers: [cite("The license scope may cover some data center GPU shipments (pending company disclosure)", 7, [POLICY_EVIDENCE], [])],
      counter_evidence: [cite("The peer basket rose 0.39% at the same time; most of the gain is a sector-wide move", 8, [], QUOTES)],
      unexplained: [],
      concurrent_events: [cite("Cloud customer added orders (media report, after the move began)", 6, [NEWS_EVIDENCE], [])],
      // AC-42 display: SYNTHETIC valuation background (no licensed source exists yet, D-16)
      valuation_context: {
        as_of: "2026-12-01T13:00:00.000Z",
        fwd_pe: 38.2,
        fwd_pe_pctile_3y: 0.85,
        peer_median_fwd_pe: 24.6,
        ev_sales_ntm: null,
        source_id: "src_valuation_synthetic",
        note: "Forward P/E at the 85th percentile of the last 3 years (fictional)",
      },
    },
    reasoning_trace: trace,
  } as unknown as EventAnalysisVersions;
  const quote = (id: string, ts: string, mid: number): ReferenceQuotes => ({
    quote_id: id,
    security_id: snapshot.security_id,
    quote_ts: ts,
    received_at: ts,
    session_type: "regular",
    trade_date: ts.slice(0, 10),
    venue_scope: "sip_nms",
    is_form_t: false,
    bid: mid - 0.01,
    ask: mid + 0.01,
    mid,
    last: mid,
    spread_bp: 1.4,
    price_type: "nbbo_mid",
    quality_flags: [],
    is_qualifying: true,
    quote_rule_version: "quote-0.1",
    vendor_source_id: "src_quotes_vendor",
    adjustment_basis: "raw",
  });
  const byId = new Map(items.map((i) => [i.item_id, i]));
  const short = (id: string) => {
    const i = byId.get(id)!;
    return { item_id: i.item_id, title: i.title, channel: i.channel, disposition: i.disposition };
  };
  const cited = new Set(trace.flatMap((s) => s.inputs.item_ids));
  return {
    snapshot,
    analyses: [{ ...analysis, event_identity: "policy_export|demo_001 (fictional)" }],
    refs: {
      evidence: {
        [POLICY_EVIDENCE]: { evidence_id: POLICY_EVIDENCE, claim: "Rule text published (fictional)", verification_status: "primary_confirmed", item_ids: [POLICY_ITEM] },
        [NEWS_EVIDENCE]: { evidence_id: NEWS_EVIDENCE, claim: "A cloud customer added orders (fictional)", verification_status: "media_report", item_ids: [NEWS_ITEM] },
      },
      quotes: { [QUOTES[0]]: quote(QUOTES[0], "2026-12-01T15:15:00.000Z", 181.2), [QUOTES[1]]: quote(QUOTES[1], "2026-12-01T15:19:59.000Z", 182.31) },
      items: Object.fromEntries([...cited].map((id) => [id, short(id)])),
    },
  };
}
