// Step 1 collection list logic (DP 2.26; D-45; DC §3.2, §6 GET /api/securities/{id}/collection): filters, paging
// cursor, restricted-item masking and labels. Shared by the fixture source and unit tests; the Supabase source runs
// the same filters in SQL (PostgREST).
import type { CollectionItems } from "contracts";

export const PAGE_SIZE = 50;

// Same meaning as services/py/sr/evidence/collection_log.py RESTRICTED_PLACEHOLDER (that one is still Chinese)
export const RESTRICTED_PLACEHOLDER = "[Restricted material: under compliance review, content hidden]";

export interface CollectionQuery {
  channel?: string;
  category?: string;
  disposition?: string; // a disposition, or "excluded" = the three excluded_* values (counts.excluded)
  q?: string; // title search
  cursor?: string;
  focus?: string; // an item id: the page holding it, filters cleared (a reasoning citation)
}

export const EXCLUDED = ["excluded_irrelevant", "excluded_after_asof", "excluded_restricted"];

/** The dispositions a filter value stands for. */
export function dispositions(v: string | undefined): string[] | null {
  if (!v) return null;
  return v === "excluded" ? EXCLUDED : [v];
}

/** Items are ordered by item_id (ULIDs: collection order). The cursor is the offset, base36. */
export function encodeCursor(offset: number): string {
  return `o${offset.toString(36)}`;
}

export function decodeCursor(c: string | undefined): number {
  if (!c || !/^o[0-9a-z]+$/.test(c)) return 0;
  const n = parseInt(c.slice(1), 36);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

/** Restricted material is shown as a placeholder only: no title, snippet or mentions leave the server. */
export function mask(i: CollectionItems): CollectionItems {
  if (i.disposition !== "excluded_restricted") return i;
  return { ...i, title: RESTRICTED_PLACEHOLDER, snippet: null, mentions: [], doc_version_id: null };
}

export function matches(i: CollectionItems, q: CollectionQuery): boolean {
  const d = dispositions(q.disposition);
  if (q.channel && i.channel !== q.channel) return false;
  if (q.category && i.category !== q.category) return false;
  if (d && !d.includes(i.disposition)) return false;
  if (q.q) {
    if (i.disposition === "excluded_restricted") return false; // never searchable by hidden content
    if (!i.title.toLowerCase().includes(q.q.toLowerCase())) return false;
  }
  return true;
}

export interface Page {
  items: CollectionItems[];
  total: number;
  offset: number;
  next_cursor: string | null;
  prev_cursor: string | null;
  focus_found: boolean;
}

/** One page of a run's items (in memory). With `focus`, filters are cleared and the page holding that item is returned. */
export function page(all: CollectionItems[], q: CollectionQuery, size = PAGE_SIZE): Page {
  const sorted = [...all].sort((a, b) => (a.item_id < b.item_id ? -1 : a.item_id > b.item_id ? 1 : 0));
  let rows = sorted;
  let offset = decodeCursor(q.cursor);
  let focus_found = false;
  if (q.focus) {
    const idx = sorted.findIndex((i) => i.item_id === q.focus);
    focus_found = idx >= 0;
    if (focus_found) offset = Math.floor(idx / size) * size;
  } else rows = sorted.filter((i) => matches(i, q));
  return window(rows.slice(offset, offset + size).map(mask), rows.length, offset, size, focus_found);
}

export function window(items: CollectionItems[], total: number, offset: number, size: number, focus_found = false): Page {
  return {
    items,
    total,
    offset,
    next_cursor: offset + size < total ? encodeCursor(offset + size) : null,
    prev_cursor: offset > 0 ? encodeCursor(Math.max(0, offset - size)) : null,
    focus_found,
  };
}

export const CHANNELS = [
  "filing",
  "insider_filing",
  "company_ir",
  "news_wire",
  "policy",
  "court",
  "macro",
  "expectation",
  "peer_company",
  "market_data",
  "user_submission",
] as const;

export const CHANNEL_LABEL: Record<string, string> = {
  filing: "SEC filings",
  insider_filing: "Form 4",
  company_ir: "Company IR",
  news_wire: "Newswire",
  policy: "Policy",
  court: "Courts",
  macro: "Macro",
  expectation: "Expectations",
  peer_company: "Peer companies",
  market_data: "Market data",
  user_submission: "User supplement",
};

export const CATEGORIES = [
  "earnings_guidance",
  "policy_export",
  "customer_demand",
  "supply_chain",
  "m_and_a",
  "litigation",
  "management",
  "product",
  "capital_return",
  "macro",
  "analyst_rating",
  "insider_trade",
  "market_data",
  "other",
] as const;

export const CATEGORY_LABEL: Record<string, string> = {
  earnings_guidance: "Earnings & guidance",
  policy_export: "Export policy",
  customer_demand: "Customer demand",
  supply_chain: "Supply chain",
  m_and_a: "M&A",
  litigation: "Litigation",
  management: "Management",
  product: "Product",
  capital_return: "Capital return",
  macro: "Macro",
  analyst_rating: "Analyst ratings",
  insider_trade: "Insider trades",
  market_data: "Market data",
  other: "Other",
};

export const DISPOSITION_LABEL: Record<string, string> = {
  kept: "Kept",
  duplicate: "Duplicate",
  excluded_irrelevant: "Excluded: irrelevant",
  excluded_after_asof: "Excluded: after analysis time",
  excluded_restricted: "Excluded: restricted",
  pending_review: "Pending review",
  fetch_failed: "Fetch failed",
};

// The step-bar / filter buckets, with the counts key each one reads (DC collection_runs.counts)
export const BUCKETS: { key: string; filter: string; label: string }[] = [
  { key: "kept", filter: "kept", label: "Kept" },
  { key: "duplicate", filter: "duplicate", label: "Deduplicated" },
  { key: "excluded", filter: "excluded", label: "Excluded" },
  { key: "pending_review", filter: "pending_review", label: "Pending review" },
  { key: "failed", filter: "fetch_failed", label: "Failed" },
];

export const TRACE_KIND_LABEL: Record<string, string> = {
  market_fact: "Market fact",
  timing_check: "Timing check",
  evidence_fact: "Evidence",
  attribution: "Attribution",
  counter_check: "Counter-evidence",
  analogue: "Historical analogue",
  gap: "Gap",
  conclusion: "Conclusion",
};

/** collection_runs.counts aggregated from the items (same shape as sr.evidence.collection_log.counts_from_items). */
export function countsFromItems(items: Pick<CollectionItems, "disposition" | "channel" | "category">[]): Record<string, unknown> {
  const n = (d: string) => items.filter((i) => i.disposition === d).length;
  const tally = (k: "channel" | "category") => {
    const m: Record<string, number> = {};
    for (const i of items) m[i[k]] = (m[i[k]] ?? 0) + 1;
    return m;
  };
  const matrix: Record<string, Record<string, number>> = {};
  for (const i of items) {
    const row = (matrix[i.channel] ??= {});
    row[i.category] = (row[i.category] ?? 0) + 1;
  }
  return {
    fetched: items.length,
    kept: n("kept"),
    duplicate: n("duplicate"),
    excluded: n("excluded_irrelevant") + n("excluded_after_asof") + n("excluded_restricted"),
    excluded_irrelevant: n("excluded_irrelevant"),
    excluded_after_asof: n("excluded_after_asof"),
    excluded_restricted: n("excluded_restricted"),
    pending_review: n("pending_review"),
    failed: n("fetch_failed"),
    by_channel: tally("channel"),
    by_category: tally("category"),
    matrix,
  };
}

/** The channel x category matrix of a run's counts (older runs without `matrix` show the row / column totals only). */
export function matrixOf(counts: Record<string, unknown>): Record<string, Record<string, number>> {
  const m = counts.matrix;
  return m && typeof m === "object" ? (m as Record<string, Record<string, number>>) : {};
}
