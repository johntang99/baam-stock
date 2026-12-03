// Fixture onboarding (SYNTHETIC): a synchronous stand-in for the Python workflow (sr.onboarding.workflow) so the
// onboarding pages can be developed and e2e-tested without a database. The numbers are invented; the stage rules
// match the real flow: draft -> profile review (waits for approval) -> sources -> backfill -> validation, which
// blocks on the D-35 news-time gate and the D-32 extraction gate until an admin waives them; then training (market +
// sector layers, company offset as a candidate only) and shadow, which waits for 20 sessions of the new company
// (DP 3.08-3.09). A finished MRVL request (active) is seeded to show stages 6-8 complete.
import type { OnboardingAudit, OnboardingRequests } from "contracts";

import { DataError, ROLE_RANK } from "./types.ts";
import type { OnboardingAction, OnboardingDetail, OnboardingTier, Viewer } from "./types.ts";

const ITEMS: [string, string, string][] = [
  ["identifiers", "draft", "Identifier resolution (CIK, exchange, ticker validity)"],
  ["profile", "profile_review", "Company profile review (metrics, exposures, regulators)"],
  ["benchmark", "sources_configured", "Peer basket version (excluding the company itself)"],
  ["sources", "sources_configured", "Event sources (SEC / IR / news / policy)"],
  ["backfill_quotes", "backfilling", "Historical quote backfill and coverage"],
  ["quote_quality", "data_validated", "Qualifying quote rate and sync success rate (D-35 ≥ 95%)"],
  ["news_time", "data_validated", "News timestamp precision audit (D-35 known ≥ 90%)"],
  ["llm_spotcheck", "data_validated", "Event backfill + LLM extraction spot check (D-32)"],
  ["dataset", "training", "Training dataset version"],
  ["model_eval", "training", "Market + sector layer model evaluation"],
  ["shadow_days", "shadow", "Shadow ≥ 20 trading days"],
  ["approval", "active", "Approval (reviewer)"],
];

type Item = { item: string; status: "todo" | "done" | "failed" | "waived"; evidence: string | null; label: string; stage: string; detail: Record<string, unknown> };
interface Entry {
  req: OnboardingRequests;
  audit: OnboardingAudit[];
  blockedFrom: string | null;
}

export interface OnbStore {
  onb: Map<string, Entry>;
}

const iso = () => new Date().toISOString();

function items(e: Entry): Item[] {
  return e.req.checklist as unknown as Item[];
}

function set(e: Entry, item: string, status: Item["status"], evidence: string | null, detail: Record<string, unknown> = {}) {
  const it = items(e).find((x) => x.item === item)!;
  if (it.status === "waived" && status === "failed") return;
  Object.assign(it, { status, evidence, detail });
}

function log(e: Entry, action: OnboardingAudit["action"], actor: string, extra: Partial<OnboardingAudit> = {}) {
  e.audit.push({
    audit_id: `oaud_FIXTURE${String(e.audit.length + 1).padStart(4, "0")}`,
    onboarding_id: e.req.onboarding_id,
    action,
    actor,
    at: iso(),
    detail: {},
    ...extra,
  } as OnboardingAudit);
}

function move(e: Entry, to: string, actor: string) {
  log(e, "stage_advanced", actor, { from_stage: e.req.stage, to_stage: to } as Partial<OnboardingAudit>);
  e.req.stage = to as OnboardingRequests["stage"];
}

function block(e: Entry, reasons: string[], actor: string) {
  e.blockedFrom = e.req.stage;
  log(e, "blocked", actor, { from_stage: e.req.stage, to_stage: "blocked", reason: reasons.join("; ") } as Partial<OnboardingAudit>);
  e.req.stage = "blocked";
  e.req.blocked_reason = reasons.join("; ");
}

const stageDone = (e: Entry) => items(e).filter((i) => i.stage === e.req.stage).every((i) => i.status === "done" || i.status === "waived");

/** Runs stages until a person must act, like the worker chaining onboarding_step jobs. */
function run(e: Entry, actor: string): string {
  for (let guard = 0; guard < 10; guard++) {
    const st = e.req.stage;
    if (st === "draft") {
      set(e, "identifiers", "done", "cik=0009999101 (synthetic)", { cik: "0009999101", exchange: "XNYS" });
      e.req.cik = "0009999101";
      e.req.primary_exchange = "XNYS";
    } else if (st === "profile_review") {
      const p = items(e).find((i) => i.item === "profile")!;
      if (p.status !== "done" && p.status !== "waived" && !p.detail.draft) {
        set(e, "profile", "todo", null, {
          draft: {
            profile: {
              industry_template: "semiconductor",
              key_metrics: ["revenue", "gross_margin_pct", "datacenter_revenue", "inventory_days"],
              exposures: { customers: [{ value: "accelerator designers", quote: "Our largest customers are designers of accelerators." }] },
            },
            items: [{ field: "customer", value: "accelerator designers", quote: "Our largest customers are designers of accelerators." }],
            note: "SYNTHETIC draft (fixture)",
          },
        });
        log(e, "profile_drafted", actor, { item: "profile" } as Partial<OnboardingAudit>);
      }
      if (!stageDone(e)) return "waiting";
    } else if (st === "sources_configured") {
      set(e, "benchmark", "done", "benchmark_version_id=bmv_semis_peer_ex_x_v1", {});
      set(e, "sources", "done", "SEC EDGAR + Federal Register; IR feed pending", {});
      e.req.benchmark_version_id = `bmv_semis_peer_ex_${e.req.ticker.toLowerCase()}_v1`;
    } else if (st === "backfilling") {
      e.req.backfill_report = {
        years: 3.1,
        coverage_pct: 99.2,
        qualifying_quote_pct: 97.8,
        sync_success_pct: 96.4,
        news_time_known_pct: 81,
        synthetic: true,
      };
      set(e, "backfill_quotes", "done", "report_complete=true", {});
    } else if (st === "data_validated") {
      set(e, "backfill_quotes", "done", null, {});
      set(e, "quote_quality", "done", null, {});
      set(e, "news_time", "failed", "News timestamp precision known 81% < 90%", {});
      set(e, "llm_spotcheck", "failed", "LLM extraction failed D-32 (awaiting the 1.18 evaluation)", {});
      const bad = items(e).filter((i) => i.stage === "data_validated" && i.status === "failed");
      if (bad.length) {
        block(e, bad.map((i) => i.evidence ?? i.item), actor);
        return "blocked";
      }
    } else if (st === "training") {
      const t = e.req.ticker.toLowerCase();
      const ds = trained(t);
      set(e, "dataset", "done", `dataset_version_id=${ds.dataset.dataset_version_id}`, ds.dataset);
      set(e, "model_eval", "done", `gate=pass (holdout)`, ds.model_eval);
      e.req.dataset_version_id = String(ds.dataset.dataset_version_id);
      e.req.model_version_id = ds.model_eval.models.market_sector;
      e.req.param_policy = "market_sector_only";
    } else if (st === "shadow") {
      set(e, "shadow_days", "todo", "sessions=0", { sessions: 0, needed: 20, security_id: `sec_${e.req.ticker.toLowerCase()}` });
      return "waiting";
    } else return "noop";
    if (!stageDone(e)) return "waiting";
    const order = ["draft", "profile_review", "sources_configured", "backfilling", "data_validated", "training", "shadow"];
    move(e, order[order.indexOf(st) + 1], actor);
  }
  return "waiting";
}

/** SYNTHETIC stage-6 result (fixture): a pool dataset, the market + sector model and the company offset candidate. */
function trained(t: string) {
  const models = { market_sector: `mdl_fx_onb_${t}_market_sector_v1`, market_sector_company: `mdl_fx_onb_${t}_market_sector_company_v1` };
  return {
    dataset: {
      dataset_version_id: `ds_fx_onb_${t}_regular_60m_v1`,
      pool: ["sec_amd", "sec_avgo", "sec_mu", "sec_nvda", `sec_${t}`],
      n_rows: 41_250,
      n_rows_new_security: 8_180,
      n_holdout_rows_new_security: 790,
    },
    model_eval: {
      comparator: "mdl_fx_regular_60m_market_logit_v3",
      models,
      model_ids: Object.values(models),
      holdout_evaluation_id: `eval_fx_onb_${t}_holdout`,
      gate_result: "pass",
      failed_conditions: [],
      company_score: { n: 790, brier_candidate: 0.5912, brier_comparator: 0.6034, brier_paired_diff: -0.0122 },
      company_offset: { holdout_improved: false },
    },
  };
}

/** A finished request (SYNTHETIC): MRVL went through stages 6-8; the company offset failed D-36 and stays off. */
export function seedOnboardings(s: OnbStore) {
  const ds = trained("mrvl");
  const at = "2026-11-27T21:30:00.000Z";
  const checklist = ITEMS.map(([item, stage, label]) => ({ item, stage, label, status: "done", evidence: null, detail: {} }) as Item);
  const it = (name: string) => checklist.find((x) => x.item === name)!;
  it("news_time").status = "waived";
  it("llm_spotcheck").status = "waived";
  Object.assign(it("dataset"), { evidence: `dataset_version_id=${ds.dataset.dataset_version_id}`, detail: ds.dataset });
  Object.assign(it("model_eval"), { evidence: "gate=pass (holdout)", detail: ds.model_eval });
  Object.assign(it("shadow_days"), { evidence: "sessions=22", detail: { sessions: 22, needed: 20, security_id: "sec_mrvl" } });
  Object.assign(it("approval"), {
    evidence: "deployment_id=dep_fx_onb_mrvl",
    detail: {
      submitted_model_version_id: ds.model_eval.models.market_sector,
      submitted_by: "fixture-researcher",
      evaluation_id: "eval_fx_onb_mrvl_shadow",
      param_policy: "market_sector_only",
      company_score: { n: 812, brier_candidate: 0.5887, brier_comparator: 0.6019, brier_paired_diff: -0.0132 },
      company_offset: { enabled: false, gate_result: "fail", failed_conditions: ["company_offset_holdout_not_improved", "company_offset_shadow_not_improved"] },
      deployment_id: "dep_fx_onb_mrvl",
      approved_by: "fixture-reviewer",
      approved_at: at,
    },
  });
  const req = {
    onboarding_id: "onb_FIXTURE_MRVL",
    ticker: "MRVL",
    cik: "0009999106",
    primary_exchange: "XNAS",
    requested_by: "fixture-researcher",
    approved_by: "fixture-reviewer",
    target_tier: "batch2",
    stage: "active",
    checklist,
    param_policy: "market_sector_only",
    dataset_version_id: ds.dataset.dataset_version_id,
    model_version_id: ds.model_eval.models.market_sector,
    benchmark_version_id: "bmv_semis_peer_ex_mrvl_v1",
    profile_version_id: "cpv_mrvl_v1",
    backfill_report: { years: 3.2, coverage_pct: 99.4, qualifying_quote_pct: 97.1, sync_success_pct: 96.8, news_time_known_pct: 92.5, synthetic: true },
  } as unknown as OnboardingRequests;
  const e: Entry = { req, audit: [], blockedFrom: null };
  for (const [action, from, to, actor] of [
    ["created", null, "draft", "fixture-researcher"],
    ["stage_advanced", "data_validated", "training", "system"],
    ["stage_advanced", "training", "shadow", "system"],
    ["stage_advanced", "shadow", "active", "system"],
  ] as const)
    e.audit.push({ audit_id: `oaud_FIXTURE_MRVL_${e.audit.length + 1}`, onboarding_id: req.onboarding_id, action, actor, at,
      from_stage: from, to_stage: to, detail: {} } as unknown as OnboardingAudit); // prettier-ignore
  s.onb.set(req.onboarding_id, e);
}

export function createOnboarding(s: OnbStore, viewer: Viewer, ticker: string, tier: OnboardingTier) {
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) throw new DataError("forbidden", "researcher or above");
  const t = ticker.trim().toUpperCase();
  for (const e of s.onb.values())
    if (e.req.ticker === t && e.req.stage !== "rejected" && e.req.stage !== "active") return { onboarding_id: e.req.onboarding_id, created: false };
  const id = `onb_FIXTURE${String([...s.onb.keys()].filter((k) => /^onb_FIXTURE\d+$/.test(k)).length + 1).padStart(4, "0")}`;
  const req = {
    onboarding_id: id,
    ticker: t,
    requested_by: viewer.userId,
    target_tier: tier,
    stage: "draft",
    checklist: ITEMS.map(([item, stage, label]) => ({ item, stage, label, status: "todo", evidence: null, detail: {} })),
    param_policy: "market_sector_only",
  } as unknown as OnboardingRequests;
  const e: Entry = { req, audit: [], blockedFrom: null };
  log(e, "created", viewer.userId, { to_stage: "draft" } as Partial<OnboardingAudit>);
  s.onb.set(id, e);
  run(e, viewer.userId);
  return { onboarding_id: id, created: true };
}

export function onboardingAction(s: OnbStore, viewer: Viewer, id: string, a: OnboardingAction): { result: string | null } {
  const e = s.onb.get(id);
  if (!e) throw new DataError("not_found", id);
  const rank = ROLE_RANK[viewer.role];
  if (rank < ROLE_RANK.researcher) throw new DataError("forbidden", "researcher or above");
  switch (a.kind) {
    case "advance":
      if (["blocked", "rejected", "active", "paused"].includes(e.req.stage)) throw new DataError("invalid", `cannot advance from ${e.req.stage}`);
      return { result: run(e, viewer.userId) };
    case "approve_profile":
      if (e.req.stage !== "profile_review") throw new DataError("invalid", "not in profile_review");
      e.req.profile_version_id = `cpv_${e.req.ticker.toLowerCase()}_v1`;
      if (a.target_tier) e.req.target_tier = a.target_tier;
      set(e, "profile", "done", `profile_version_id=${e.req.profile_version_id}`, { profile: a.profile });
      log(e, "profile_approved", viewer.userId, { item: "profile" } as Partial<OnboardingAudit>);
      return { result: e.req.profile_version_id };
    case "block":
      block(e, [a.reason], viewer.userId);
      return { result: "blocked" };
    case "unblock": {
      if (e.req.stage !== "blocked") return { result: e.req.stage };
      if (items(e).some((i) => i.status === "failed")) throw new DataError("invalid", "checklist items still failed: fix or waive them first");
      const back = e.blockedFrom ?? "draft";
      log(e, "unblocked", viewer.userId, { from_stage: "blocked", to_stage: back } as Partial<OnboardingAudit>);
      e.req.stage = back as OnboardingRequests["stage"];
      e.req.blocked_reason = null;
      return { result: back };
    }
    case "waive": {
      if (rank < ROLE_RANK.admin) throw new DataError("forbidden", "only admin may waive");
      const it = items(e).find((i) => i.item === a.item);
      if (!it) throw new DataError("invalid", `unknown checklist item ${a.item}`);
      const prev = it.status;
      if (prev === "done" || prev === "waived") return { result: prev };
      it.status = "waived";
      log(e, "item_waived", viewer.userId, { item: a.item, reason: a.reason, detail: { previous_status: prev } } as Partial<OnboardingAudit>);
      return { result: "waived" };
    }
    case "reject":
      log(e, "rejected", viewer.userId, { from_stage: e.req.stage, to_stage: "rejected", reason: a.reason } as Partial<OnboardingAudit>);
      e.req.stage = "rejected";
      return { result: "rejected" };
  }
}

export function detail(s: OnbStore, id: string): OnboardingDetail | null {
  const e = s.onb.get(id);
  return e ? { request: e.req, audit: e.audit } : null;
}
