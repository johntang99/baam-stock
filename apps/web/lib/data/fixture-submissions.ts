// User submissions and supplement runs in the fixture source (DP 2.27-2.29; AC-59-AC-61). SYNTHETIC / fictional: the
// verification outcome follows the same rules as sr.submissions.verify, decided from the URL / text instead of a
// real fetch (no network). Verification "takes" two fixture steps so the page's progress can be seen.
import type { CollectionItems, EventAnalysisVersions, Predictions, UserSubmissions } from "contracts";

import { finalCategories, isTerminal, suggestCategories, type SubmissionInput } from "../submissions.ts";
import { DataError } from "./types.ts";
import type { Viewer } from "./types.ts";

export interface SubRecord {
  sub: UserSubmissions; // the final outcome
  createdMs: number;
}

// SYNTHETIC pages the fixture "fetches" (anything else is judged from its URL)
const PAGES: Record<string, { title: string; text: string }> = {
  "https://www.reuters.com/technology/synthetic-nvda-orders": {
    title: "Hyperscaler orders lift NVIDIA (fictional)",
    text: "A hyperscaler customer placed new orders; bookings and demand rose while foundry capacity and wafer supply remain tight.",
  },
};
const PRIMARY = ["sec.gov", "federalregister.gov", "bis.gov", "bis.doc.gov", "investor.nvidia.com", "ir.amd.com", "investors.broadcom.com", "investors.micron.com"];
const MEDIA = ["reuters.com", "bloomberg.com", "wsj.com", "ft.com", "cnbc.com", "apnews.com"];
const under = (host: string, names: string[]) => names.some((n) => host === n || host.endsWith(`.${n}`));
const MNPI = ["material non-public", "material nonpublic", "not for public release", "not for distribution", "internal use only"];

const check = (c: string, ok: boolean | null, note = "") => ({ check: c, result: ok === null ? "n_a" : ok ? "pass" : "fail", note }) as NonNullable<UserSubmissions["verification"]["checks"]>[number];

function outcome(
  input: SubmissionInput,
  items: CollectionItems[],
  earlier: UserSubmissions[],
): Pick<UserSubmissions, "status" | "verification" | "missed_by_system" | "system_categories"> & { title: string } {
  const checks: NonNullable<UserSubmissions["verification"]["checks"]> = [];
  const ver: UserSubmissions["verification"] = { fetched_ok: false };
  let title = (input.text ?? input.url ?? "").slice(0, 120);
  let body = `${input.text ?? ""} ${input.user_note ?? ""}`;
  let host = "";
  if (input.input_kind === "link") {
    const u = new URL(input.url!);
    host = u.hostname.toLowerCase();
    const page = PAGES[input.url!];
    const privateHost = host === "localhost" || /^(127\.|10\.|192\.168\.|169\.254\.)/.test(host);
    if (privateHost || /(^|\/)(404|gone)/.test(u.pathname)) {
      checks.push(check("link_reachable", false, privateHost ? "not a public address" : "http 404"));
      return { status: "fetch_failed", verification: { ...ver, http_status: privateHost ? null : 404, checks }, missed_by_system: null, system_categories: [], title };
    }
    checks.push(check("link_reachable", true, "http 200"));
    Object.assign(ver, { fetched_ok: true, http_status: 200, canonical_url: input.url });
    title = page?.title ?? decodeURIComponent(u.pathname.split("/").filter(Boolean).pop() ?? host).replace(/[-_]/g, " ");
    body = `${page?.text ?? u.pathname.replace(/[-_/]/g, " ")} ${input.user_note ?? ""}`;
  } else checks.push(check("link_reachable", null, "no link"));
  const system_categories = suggestCategories(body) as UserSubmissions["system_categories"];
  const low = `${body} ${input.url ?? ""}`.toLowerCase();
  const leak = MNPI.find((m) => low.includes(m)) ?? (low.includes("leak") ? "leak" : null);
  checks.push(check("mnpi_screen", !leak, leak ?? ""));
  if (leak) return { status: "rejected_restricted", verification: { ...ver, checks }, missed_by_system: null, system_categories, title };
  const content = (input.text ?? title).trim().toLowerCase();
  const dupItem = items.find((i) => i.title.trim().toLowerCase() === content);
  const dupSub = earlier.find((e) => (e.text ?? "").trim().toLowerCase() === content && e.item_id);
  const dup = dupItem?.item_id ?? dupSub?.item_id ?? null;
  checks.push(check("duplicate_check", !dup, dup ? `duplicate of ${dup}` : ""));
  if (dup) return { status: "duplicate", verification: { ...ver, duplicate_of_item_id: dup, checks }, missed_by_system: null, system_categories, title };
  if (!host) return { status: "unverified", verification: { ...ver, checks }, missed_by_system: null, system_categories, title };
  const kind = under(host, PRIMARY) ? "primary" : under(host, MEDIA) ? "media" : "unknown";
  checks.push(check("domain_reputation", kind !== "unknown", kind));
  const origin = kind === "primary" ? input.url! : low.includes("8-k") || low.includes("filing") ? "https://www.sec.gov/Archives/edgar/data/1045810/synthetic-8k.htm" : null;
  checks.push(check("origin_traced", origin !== null, origin ?? "no original source"));
  if (!origin) return { status: kind === "media" ? "media_level" : "unverified", verification: { ...ver, checks }, missed_by_system: null, system_categories, title };
  checks.push(check("content_matches_origin", true, "shared terms 6"), check("timestamp_consistent", true, "origin before submission"));
  return {
    status: "verified_primary",
    verification: { ...ver, origin_url: origin, origin_source_id: under(new URL(origin).hostname, ["sec.gov"]) ? "src_sec_edgar" : "src_company_ir", origin_published_at: "2026-12-01T13:00:00.000Z", checks },
    missed_by_system: low.includes("missed"),
    system_categories,
    title,
  };
}

const DISPOSITION: Record<string, CollectionItems["disposition"]> = {
  verified_primary: "kept",
  media_level: "kept",
  unverified: "pending_review",
  duplicate: "duplicate",
  rejected_restricted: "excluded_restricted",
  fetch_failed: "fetch_failed",
};

export function createSubmission(
  subs: Map<string, SubRecord>,
  items: CollectionItems[],
  subItems: CollectionItems[],
  viewer: Viewer,
  securityId: string,
  input: SubmissionInput,
  nowMs: number,
  clockIso: string,
): { submission_id: string; created: boolean; status: string } {
  const mine = [...subs.values()].filter((r) => r.sub.submitted_by === viewer.userId);
  const same = mine.find((r) =>
    input.input_kind === "link" ? r.sub.url === input.url : r.sub.text === input.text && r.sub.security_ids.includes(securityId),
  );
  if (same) return { submission_id: same.sub.submission_id, created: false, status: same.sub.status };
  if (mine.filter((r) => nowMs - r.createdMs < 600_000).length >= 20) throw new DataError("invalid", "too many submissions; try again in a few minutes");
  const id = `sub_FIXTURE${String(subs.size + 1).padStart(4, "0")}`;
  const o = outcome(input, [...items, ...subItems], [...subs.values()].map((r) => r.sub));
  const itemId = `ci_fx_sub_${String(subs.size + 1).padStart(4, "0")}`;
  const sub: UserSubmissions = {
    submission_id: id,
    submitted_by: viewer.userId,
    security_ids: [securityId],
    input_kind: input.input_kind,
    url: input.url ?? null,
    text: input.text ?? null,
    file_path: null,
    user_note: input.user_note ?? null,
    user_categories: input.user_categories,
    system_categories: o.system_categories,
    final_categories: finalCategories(input.user_categories, o.system_categories),
    submitted_at: clockIso,
    status: o.status,
    verification: { ...o.verification, content_hash: null },
    item_id: itemId,
    missed_by_system: o.missed_by_system,
    supplement_run_id: null,
    visibility: o.status === "verified_primary" || o.status === "media_level" ? "shared" : "submitter_and_reviewers",
  };
  subs.set(id, { sub, createdMs: nowMs });
  subItems.push({
    item_id: itemId,
    collection_run_id: `col_sub_fixture${subs.size}`,
    source_id: "src_user_submission",
    channel: "user_submission",
    submission_id: id,
    submitted_by: viewer.userId,
    category: sub.final_categories[0] as CollectionItems["category"],
    title: o.status === "rejected_restricted" ? "[Restricted material: under compliance review, content hidden]" : o.title,
    mentions: [],
    disposition: DISPOSITION[o.status],
    linked_evidence_ids: [],
    received_at: clockIso,
    available_at: clockIso,
  } as CollectionItems);
  return { submission_id: id, created: true, status: "received" };
}

/** The submission as seen at nowMs: received -> verifying -> its outcome after two fixture steps. */
export function viewSubmission(r: SubRecord, nowMs: number, stepMs: number): UserSubmissions {
  const age = nowMs - r.createdMs;
  if (age >= 2 * stepMs) return r.sub;
  return {
    ...r.sub,
    status: age < stepMs ? "received" : "verifying",
    system_categories: [],
    final_categories: r.sub.user_categories,
    verification: {},
    item_id: null,
    missed_by_system: null,
    visibility: "submitter_and_reviewers",
  };
}

export const terminalAt = (r: SubRecord, nowMs: number, stepMs: number): boolean => isTerminal(viewSubmission(r, nowMs, stepMs).status);

const USER_STEP: Record<string, [string, string, string | null]> = {
  verified_primary: ["evidence_fact", "User supplement (original source verified): {}", "medium"],
  media_level: ["evidence_fact", "User supplement (media source only; cannot on its own count as an observed fact): {}", "low"],
  duplicate: ["gap", "User supplement duplicates an existing item: {}", null],
  unverified: ["gap", "User-provided, unverified: {} (not a model input)", null],
  fetch_failed: ["gap", "User-provided link could not be opened, unverified: {} (not a model input)", null],
};

/** The supplement's analysis version: the original's trace + the user steps before the conclusion (sr.events.explain). */
export function afterAnalysis(before: EventAnalysisVersions, subs: UserSubmissions[], titles: Record<string, string>, runId: string): EventAnalysisVersions {
  const trace = ((before.reasoning_trace ?? []) as unknown as Record<string, unknown>[]).map((x) => ({ ...x }));
  const last = trace.pop();
  for (const s of subs) {
    const [kind, text, confidence] = USER_STEP[s.status] ?? USER_STEP.unverified;
    trace.push({
      step: trace.length + 1,
      kind,
      inputs: { item_ids: [s.item_id], quote_ids: [], evidence_ids: [], analysis_ids: [] },
      rule: kind === "evidence_fact" ? "User supplement: usable as evidence only after passing verification" : "Unverified user information is listed only as a gap",
      conclusion: text.replace("{}", titles[s.submission_id] ?? s.submission_id),
      confidence,
    });
  }
  if (!subs.some((s) => s.status === "verified_primary" || s.status === "media_level"))
    trace.push({ step: trace.length + 1, kind: "gap", inputs: { item_ids: subs.map((s) => s.item_id) }, rule: null, conclusion: "None of the user supplements is verified; the conclusion does not change", confidence: null });
  if (last) trace.push({ ...last, step: trace.length + 1 });
  return {
    ...before,
    analysis_id: `${before.analysis_id}_sup`,
    analysis_version: before.analysis_version + 1,
    supersedes_analysis_id: before.analysis_id,
    model_versions: { ...(before.model_versions ?? {}), supplement_run_id: runId, submissions: "subm-0.1" },
    reasoning_trace: trace,
  } as unknown as EventAnalysisVersions;
}

/** New predictions: user_supplement, never primary. Verified input moves the synthetic probabilities a little;
 *  unverified input leaves them as they were (it never enters the model). */
export function afterPredictions(before: Predictions[], subs: UserSubmissions[], runId: string): Predictions[] {
  const moved = subs.some((s) => s.status === "verified_primary" || s.status === "media_level");
  return before.map((p, i) => {
    const pr = p.probabilities as Record<string, number> | null | undefined;
    const probabilities =
      pr && moved
        ? { ...pr, outperform: Math.round((pr.outperform + 0.04) * 100) / 100, underperform: Math.round((pr.underperform - 0.04) * 100) / 100 }
        : pr;
    return {
      ...p,
      prediction_id: `pred_sup_${runId.slice(-8).toLowerCase()}_${i + 1}`,
      run_id: `run_sup_${runId.slice(-8).toLowerCase()}`,
      sampling_rule: "user_supplement",
      is_primary: false,
      status: "published",
      supersedes_prediction_id: null,
      probabilities,
    } as Predictions;
  });
}
