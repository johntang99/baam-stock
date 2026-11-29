// User submissions on the page (DP 2.27-2.29; D-47, D-48; OQ-71): labels, request checks, and the category
// suggestion used by the fixture source. The real suggestion and verification run in Python
// (sr.submissions.verify); the keyword list and numbers mirror config/collection.yaml and config/submissions.yaml
// (a unit test compares them).
import type { UserSubmissions } from "contracts";

import { CATEGORIES } from "./collection.ts";

export const TERMINAL = ["verified_primary", "media_level", "unverified", "duplicate", "rejected_restricted", "fetch_failed"];
export const isTerminal = (s: string): boolean => TERMINAL.includes(s);

export const SUBMISSION_STATUS_LABEL: Record<string, string> = {
  received: "已收到，等待核验",
  fetching: "正在打开链接",
  verifying: "核验中",
  verified_primary: "原始来源已核实",
  media_level: "仅媒体来源",
  unverified: "无法核实",
  duplicate: "重复（已在系统中）",
  rejected_restricted: "受限：转合规复核",
  fetch_failed: "链接无法打开",
};

export const CHECK_LABEL: Record<string, string> = {
  link_reachable: "链接可达",
  mnpi_screen: "未公开材料筛查",
  duplicate_check: "查重",
  domain_reputation: "来源信誉",
  origin_traced: "追溯原始来源",
  content_matches_origin: "内容与原文一致",
  timestamp_consistent: "时间一致",
};

/** May this submission go into "继续分析"? (same rules as request_supplement_run, migration 0012) */
export function continuable(s: Pick<UserSubmissions, "status">, force = false): { ok: boolean; why?: string } {
  if (!isTerminal(s.status)) return { ok: false, why: "核验尚未完成" };
  if (s.status === "rejected_restricted") return { ok: false, why: "疑似未公开材料，已转合规复核，不可继续" };
  if (s.status === "duplicate" && !force) return { ok: false, why: "已在系统中；勾选“仍要重新分析”才继续" };
  return { ok: true };
}

// config/collection.yaml categories + config/submissions.yaml categories (subm-0.1)
export const KEYWORDS: Record<string, string[]> = {
  earnings_guidance: ["results for", "revenue", "earnings per", "gross margin", "guidance", "outlook", "quarterly report", "fiscal"],
  policy_export: ["export", "license requirement", "entity list", "industry and security", "bis", "controls on"],
  customer_demand: ["order", "customer", "hyperscaler", "demand", "bookings"],
  supply_chain: ["supply", "capacity", "shortage", "foundry", "wafer"],
  m_and_a: ["acquire", "acquisition", "merger", "tender offer"],
  litigation: ["lawsuit", "complaint", "court", "patent", "infringement", "settlement"],
  management: ["chief executive", "ceo", "cfo", "appoint", "resign", "board of directors"],
  product: ["launch", "unveil", "introduces", "announces new"],
  capital_return: ["dividend", "buyback", "repurchase"],
  macro: ["inflation", "cpi", "payrolls", "federal reserve", "interest rate"],
  analyst_rating: ["upgrade", "downgrade", "price target", "initiates coverage"],
  insider_trade: ["form 4", "insider"],
};
export const SUGGEST = { base: 0.35, per_hit: 0.15, cap: 0.95, threshold: 0.6 };

const count = (s: string, k: string) => s.split(k).length - 1;

export function suggestCategories(text: string): { category: string; confidence: number }[] {
  const low = text.toLowerCase();
  const out: { category: string; confidence: number }[] = [];
  for (const [category, kws] of Object.entries(KEYWORDS)) {
    const hits = kws.reduce((n, k) => n + count(low, k), 0);
    if (hits) out.push({ category, confidence: Math.round(Math.min(SUGGEST.cap, SUGGEST.base + SUGGEST.per_hit * hits) * 100) / 100 });
  }
  return out.sort((a, b) => b.confidence - a.confidence || (a.category < b.category ? -1 : 1));
}

export function finalCategories(user: string[], suggested: { category: string; confidence: number }[]): string[] {
  const out = [...new Set(user)];
  for (const s of suggested) if (s.confidence >= SUGGEST.threshold && !out.includes(s.category)) out.push(s.category);
  return out.length ? out : ["other"];
}

export interface SubmissionInput {
  input_kind: "link" | "text";
  url?: string | null;
  text?: string | null;
  user_categories: string[];
  user_note?: string | null;
}

export type CheckedSubmission = { ok: true; input: SubmissionInput } | { ok: false; error: string };

/** Body of POST /api/securities/{id}/submissions (the database function repeats these rules). */
export function checkSubmission(body: unknown): CheckedSubmission {
  if (typeof body !== "object" || body === null) return { ok: false, error: "body must be a JSON object" };
  const b = body as Record<string, unknown>;
  if (b.input_kind === "file") return { ok: false, error: "文件上传暂未开放，请提交链接或文本" };
  if (b.input_kind !== "link" && b.input_kind !== "text") return { ok: false, error: "input_kind: link | text" };
  const cats = b.user_categories ?? [];
  if (!Array.isArray(cats) || !cats.every((c) => (CATEGORIES as readonly string[]).includes(c as string)))
    return { ok: false, error: "user_categories: known categories only" };
  const note = b.user_note ?? null;
  if (note !== null && (typeof note !== "string" || note.length > 2000)) return { ok: false, error: "user_note: at most 2000 characters" };
  if (b.input_kind === "link") {
    if (typeof b.url !== "string" || b.url.length > 2048 || !/^https?:\/\/[^\s/]+/i.test(b.url))
      return { ok: false, error: "url: one http(s) link, at most 2048 characters" };
    return { ok: true, input: { input_kind: "link", url: b.url.trim(), user_categories: cats as string[], user_note: (note as string | null)?.trim() || null } };
  }
  if (typeof b.text !== "string" || !b.text.trim() || b.text.length > 20000) return { ok: false, error: "text: 1-20000 characters" };
  return { ok: true, input: { input_kind: "text", text: b.text, user_categories: cats as string[], user_note: (note as string | null)?.trim() || null } };
}
