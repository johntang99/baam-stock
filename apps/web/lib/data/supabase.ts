// Supabase data source (DP 2.07). Server side only: every query runs with the signed-in user's session, so the row
// policies of migration 0007 decide what is visible (DC §10). Writes are the three request functions only; the
// web app never holds the service-role key.
import type { SupabaseClient } from "@supabase/supabase-js";
import type {
  Alerts,
  BenchmarkVersions,
  CollectionItems,
  CollectionRuns,
  DailyBars,
  DataSourceHealth,
  EventEvidence,
  EventAnalysisVersions,
  EventMilestones,
  EventSecurityLinks,
  Events,
  ForecastAccuracyRollups,
  ForecastVsActual,
  Jobs,
  MilestoneCandidates,
  OnboardingAudit,
  OnboardingRequests,
  PipelineRunSteps,
  PipelineRuns,
  PredictionRuns,
  PredictionSettlements,
  PredictionTargets,
  Predictions,
  ReferenceQuotes,
  SecurityStateSnapshots,
  UserSubmissions,
} from "contracts";

import { supabaseAdmin } from "./admin-supabase.ts";
import { supabaseBackOffice } from "./backoffice-supabase.ts";
import { dispositions, decodeCursor, mask, PAGE_SIZE, window } from "../collection.ts";
import type { CollectionQuery } from "../collection.ts";
import type { SubmissionInput } from "../submissions.ts";
import { toMoveRow } from "../moverange.ts";
import { toAccuracyRow } from "../accuracy-rows.ts";

import { snapshotExpired } from "../validity.ts";
import type { Validity } from "../validity.ts";
import { DataError, HORIZON_ROWS } from "./types.ts";
import type {
  Headline,
  CandidateDecision,
  DataSource,
  EventFilter,
  OnboardingAction,
  OnboardingTier,
  PredictionFilter,
  ReasoningView,
  RunRequest,
  SupplementView,
  SecuritySummary,
  Viewer,
} from "./types.ts";

interface PgError {
  code?: string;
  message: string;
}

export function mapError(e: PgError): DataError {
  if (e.code === "42501") return new DataError("forbidden", e.message);
  if (e.code === "22023") return new DataError("invalid", e.message);
  if (e.code === "PGRST301" || e.code === "401") return new DataError("unauthenticated", e.message);
  return new DataError("failure", e.message);
}

function rows<T>(r: { data: unknown; error: PgError | null }): T[] {
  if (r.error) throw mapError(r.error);
  return (r.data ?? []) as T[];
}

function one<T>(r: { data: unknown; error: PgError | null }): T | null {
  return rows<T>(r)[0] ?? null;
}

export function supabaseSource(db: SupabaseClient): DataSource {
  async function targetRows(targetId: string): Promise<string[]> {
    const r = await db.from("prediction_targets").select("target_row_id").eq("target_id", targetId);
    return rows<{ target_row_id: string }>(r).map((x) => x.target_row_id);
  }

  async function summaries(filterTicker?: string): Promise<SecuritySummary[]> {
    const secs = rows<{ security_id: string; company_id: string; coverage_tier: string }>(
      await db.from("securities").select("security_id, company_id, coverage_tier").in("coverage_tier", ["pilot", "batch2", "batch3"]),
    );
    const ids = rows<{ security_id: string; value: string }>(
      await db.from("security_identifiers").select("security_id, value").eq("id_type", "ticker").is("valid_to", null),
    );
    const cos = rows<{ company_id: string; legal_name: string }>(await db.from("companies").select("company_id, legal_name"));
    const out: SecuritySummary[] = [];
    for (const s of secs) {
      const ticker = ids.find((i) => i.security_id === s.security_id)?.value ?? s.security_id;
      if (filterTicker && ticker.toLowerCase() !== filterTicker.toLowerCase()) continue;
      const snap = one<SecurityStateSnapshots>(
        await db
          .from("security_state_snapshots")
          .select("*")
          .eq("security_id", s.security_id)
          .neq("trigger_type", "user_supplement") // a supplement snapshot is never the security's current state (DP 2.28)
          .order("analysis_as_of", { ascending: false })
          .limit(1),
      );
      out.push({
        security_id: s.security_id,
        ticker,
        legal_name: cos.find((c) => c.company_id === s.company_id)?.legal_name ?? "",
        coverage_tier: s.coverage_tier,
        snapshot: snap,
        snapshot_expired: snapshotExpired(snap, Date.now()),
      });
    }
    return out.sort((a, b) => a.coverage_tier.localeCompare(b.coverage_tier) * -1 || a.ticker.localeCompare(b.ticker));
  }

  return {
    ...supabaseAdmin(db),
    ...supabaseBackOffice(db),
    kind: "supabase",
    synthetic: false,
    listSecurities: () => summaries(),
    async security(ticker: string) {
      return (await summaries(ticker))[0] ?? null;
    },
    async predictions(f: PredictionFilter) {
      let q = db
        .from("predictions")
        .select("*")
        .is("shadow_of_prediction_id", null) // shadow forecasts live on the admin shadow page only (DP 3.05)
        .order("published_at", { ascending: false })
        .limit(f.limit ?? 100);
      if (f.security_id) q = q.eq("security_id", f.security_id);
      if (f.status) q = q.eq("status", f.status);
      if (f.target_id) q = q.in("target_row_id", await targetRows(f.target_id));
      if (f.horizon === "mid") q = q.in("target_row_id", HORIZON_ROWS);
      if (f.horizon === "short") q = q.not("target_row_id", "in", `(${HORIZON_ROWS.join(",")})`);
      return rows<Predictions>(await q);
    },
    async prediction(id: string) {
      const p = one<Predictions>(await db.from("predictions").select("*").eq("prediction_id", id));
      if (!p) return null;
      const run = one<PredictionRuns>(await db.from("prediction_runs").select("*").eq("run_id", p.run_id));
      const target = one<PredictionTargets>(await db.from("prediction_targets").select("*").eq("target_row_id", p.target_row_id));
      const settlements = rows<PredictionSettlements>(
        await db.from("prediction_settlements").select("*").eq("prediction_id", id).order("settlement_version"),
      );
      const v = one<Validity>(
        await db.from("prediction_display_state").select("display_state, superseded_by").eq("prediction_id", id),
      );
      return { prediction: p, run, target, settlements, validity: v };
    },
    async dailyBars(securityIds: string[], from: string) {
      // paged: one basket is ~12 securities x ~90 sessions, above PostgREST's default row cap
      const out: DailyBars[] = [];
      const cols = "security_id, session_date, bar_version, close, split_ratio, dividend_cash, official_close_ts, available_at";
      for (let off = 0; ; off += 1000) {
        const page = rows<DailyBars>(
          await db.from("daily_bars").select(cols).in("security_id", securityIds).gte("session_date", from)
            .order("security_id").order("session_date").order("bar_version").range(off, off + 999),
        );
        out.push(...page);
        if (page.length < 1000) return out;
      }
    },
    async headlines(securityId: string, limit: number) {
      const cols = "security_id, doc_id, doc_version_id, source_id, title, canonical_url, source_published_at, source_published_precision, received_at, available_at";
      return rows<Headline>(
        await db.from("stock_headlines").select(cols).eq("security_id", securityId)
          .order("source_published_at", { ascending: false, nullsFirst: false }).limit(limit),
      );
    },
    async moveRanges(securityId: string, limit: number) {
      // shadow forecasts whose interval comes from the move model (OQ-100); internal_shadow rows are researcher+ (RLS)
      const preds = rows<Pick<Predictions, "prediction_id" | "target_row_id" | "published_at" | "target_end_at" | "interval" | "locked">>(
        await db.from("predictions").select("prediction_id, target_row_id, published_at, target_end_at, interval, locked")
          .eq("security_id", securityId).eq("is_primary", false).in("target_row_id", HORIZON_ROWS)
          .eq("interval->>method", "mv-0.1").order("published_at", { ascending: false }).limit(limit),
      );
      const ids = preds.map((p) => p.prediction_id);
      const sts = ids.length
        ? rows<Pick<PredictionSettlements, "prediction_id" | "relative_return_pp">>(
            await db.from("prediction_settlements").select("prediction_id, relative_return_pp").in("prediction_id", ids).eq("is_reporting_version", true),
          )
        : [];
      return preds.map((p) => toMoveRow(p, sts.find((x) => x.prediction_id === p.prediction_id)?.relative_return_pp ?? null));
    },
    async accuracyRows() {
      // every published daily-horizon forecast, main and shadow (internal_shadow rows are researcher+ via RLS), paged
      // past PostgREST's row cap; then their reporting settlements in id chunks (OQ-109)
      type P = Pick<Predictions, "prediction_id" | "security_id" | "target_row_id" | "is_primary" | "published_at" | "target_end_at" | "predicted_class" | "probabilities" | "interval" | "locked" | "run_id">;
      const preds: P[] = [];
      for (let from = 0; ; from += 1000) {
        const page = rows<P>(
          await db.from("predictions")
            .select("prediction_id, security_id, target_row_id, is_primary, published_at, target_end_at, predicted_class, probabilities, interval, locked, run_id")
            .in("target_row_id", HORIZON_ROWS).not("published_at", "is", null)
            .order("published_at").order("prediction_id").range(from, from + 999),
        );
        preds.push(...page);
        if (page.length < 1000) break;
      }
      type S = Pick<PredictionSettlements, "prediction_id" | "settled_at" | "stock_return_pct" | "benchmark_return_pct" | "relative_return_pp" | "outcome_class" | "hit" | "brier" | "invalid_reason">;
      const sts = new Map<string, S>();
      const ids = preds.map((p) => p.prediction_id);
      for (let i = 0; i < ids.length; i += 200) {
        const chunk = rows<S>(
          await db.from("prediction_settlements")
            .select("prediction_id, settled_at, stock_return_pct, benchmark_return_pct, relative_return_pp, outcome_class, hit, brier, invalid_reason")
            .in("prediction_id", ids.slice(i, i + 200)).eq("is_reporting_version", true),
        );
        for (const s of chunk) sts.set(s.prediction_id, s);
      }
      // each forecast's baseline: its run's class_frequency model (sr.horizon.forecast; researcher+ reads model_versions, 0007)
      const runBase = new Map<string, string>();
      const runIds = [...new Set(preds.map((p) => p.run_id))];
      for (let i = 0; i < runIds.length; i += 200) {
        const chunk = rows<{ run_id: string; baseline_model_version_id: string | null }>(
          await db.from("prediction_runs").select("run_id, baseline_model_version_id").in("run_id", runIds.slice(i, i + 200)),
        );
        for (const r of chunk) if (r.baseline_model_version_id) runBase.set(r.run_id, r.baseline_model_version_id);
      }
      const freq = new Map<string, Record<string, unknown>>();
      const baseIds = [...new Set(runBase.values())];
      for (let i = 0; i < baseIds.length; i += 200) {
        const chunk = rows<{ model_version_id: string; model_family: string; hyperparams: Record<string, unknown> | null }>(
          await db.from("model_versions").select("model_version_id, model_family, hyperparams").in("model_version_id", baseIds.slice(i, i + 200)),
        );
        for (const m of chunk) {
          const cf = m.model_family === "class_frequency" ? m.hyperparams?.class_frequency : null;
          if (cf && typeof cf === "object") freq.set(m.model_version_id, cf as Record<string, unknown>);
        }
      }
      return preds.map((p) => toAccuracyRow(p, sts.get(p.prediction_id) ?? null, freq.get(runBase.get(p.run_id) ?? "") ?? null));
    },
    async benchmark(benchmarkVersionId: string) {
      return one<BenchmarkVersions>(await db.from("benchmark_versions").select("*").eq("benchmark_version_id", benchmarkVersionId));
    },
    async fvaRow(predictionId: string) {
      return one<ForecastVsActual>(await db.from("forecast_vs_actual").select("*").eq("prediction_id", predictionId));
    },
    async forecastVsActual(securityId: string) {
      const last = one<{ session_date: string }>(
        await db.from("forecast_vs_actual").select("session_date").eq("security_id", securityId).order("session_date", { ascending: false }).limit(1),
      );
      const fva = last
        ? rows<ForecastVsActual>(
            await db.from("forecast_vs_actual").select("*").eq("security_id", securityId).eq("session_date", last.session_date).order("t0_at"),
          )
        : [];
      const rollups = rows<ForecastAccuracyRollups>(
        await db.from("forecast_accuracy_rollups").select("*").eq("security_id", securityId).eq("group_key", "all"),
      );
      return { rows: fva, rollups };
    },
    async collection(securityId: string, q: CollectionQuery, runId?: string) {
      // collection_runs / collection_items are researcher+ (0007): a viewer sees no run
      // user-submission runs (col_sub_…) are never a security's step-1 run (DP 2.27)
      let rq = db.from("collection_runs").select("*").eq("security_id", securityId).not("collection_run_id", "like", "col\\_sub\\_%");
      if (runId) rq = rq.eq("collection_run_id", runId);
      const run = one<CollectionRuns>(await rq.order("window_to", { ascending: false }).order("started_at", { ascending: false }).limit(1));
      if (!run) return null;
      const items = () => db.from("collection_items").select("*", { count: "exact" }).eq("collection_run_id", run.collection_run_id);
      let offset = decodeCursor(q.cursor);
      let query = items();
      let focus_found = false;
      if (q.focus) {
        const before = await db
          .from("collection_items")
          .select("item_id", { count: "exact", head: true })
          .eq("collection_run_id", run.collection_run_id)
          .lt("item_id", q.focus);
        const hit = one<{ item_id: string }>(await db.from("collection_items").select("item_id").eq("collection_run_id", run.collection_run_id).eq("item_id", q.focus));
        if (before.error) throw mapError(before.error);
        focus_found = hit !== null;
        if (focus_found) offset = Math.floor((before.count ?? 0) / PAGE_SIZE) * PAGE_SIZE;
      } else {
        if (q.channel) query = query.eq("channel", q.channel);
        if (q.category) query = query.eq("category", q.category);
        const d = dispositions(q.disposition);
        if (d) query = query.in("disposition", d);
        if (q.q) query = query.neq("disposition", "excluded_restricted").ilike("title", `%${q.q.replace(/[\\%_]/g, (c) => `\\${c}`)}%`);
      }
      const r = await query.order("item_id").range(offset, offset + PAGE_SIZE - 1);
      const list = rows<CollectionItems>(r).map(mask);
      return { run, ...window(list, r.count ?? list.length, offset, PAGE_SIZE, focus_found) };
    },
    async reasoning(snapshotId: string): Promise<ReasoningView | null> {
      const snapshot = one<SecurityStateSnapshots>(await db.from("security_state_snapshots").select("*").eq("snapshot_id", snapshotId));
      if (!snapshot) return null;
      const ids = snapshot.event_analysis_ids ?? [];
      const analyses = ids.length ? rows<EventAnalysisVersions>(await db.from("event_analysis_versions").select("*").in("analysis_id", ids)) : [];
      const evIds = [...new Set(analyses.map((a) => a.event_id))];
      const evs = evIds.length ? rows<{ event_id: string; identity_key: string }>(await db.from("events").select("event_id, identity_key").in("event_id", evIds)) : [];
      const want = { evidence: new Set<string>(), quotes: new Set<string>(), items: new Set<string>() };
      for (const a of analyses) {
        for (const st of (a.reasoning_trace ?? []) as { inputs?: Record<string, string[]> }[]) {
          for (const e of st.inputs?.evidence_ids ?? []) want.evidence.add(e);
          for (const x of st.inputs?.quote_ids ?? []) want.quotes.add(x);
          for (const x of st.inputs?.item_ids ?? []) want.items.add(x);
        }
      }
      const eids = [...want.evidence];
      const evidence = eids.length
        ? rows<Pick<EventEvidence, "evidence_id" | "claim" | "verification_status">>(
            await db.from("event_evidence").select("evidence_id, claim, verification_status").in("evidence_id", eids),
          )
        : [];
      type Short = Pick<CollectionItems, "item_id" | "title" | "channel" | "disposition" | "linked_evidence_ids">;
      const cols = "item_id, title, channel, disposition, linked_evidence_ids";
      const byItem = want.items.size ? rows<Short>(await db.from("collection_items").select(cols).in("item_id", [...want.items])) : [];
      const byEv = eids.length ? rows<Short>(await db.from("collection_items").select(cols).overlaps("linked_evidence_ids", eids).order("item_id")) : [];
      const quotes = want.quotes.size ? rows<ReferenceQuotes>(await db.from("reference_quotes").select("*").in("quote_id", [...want.quotes])) : [];
      const items: ReasoningView["refs"]["items"] = {};
      for (const i of [...byItem, ...byEv]) {
        const m = mask(i as CollectionItems);
        items[i.item_id] = { item_id: m.item_id, title: m.title, channel: m.channel, disposition: m.disposition };
      }
      return {
        snapshot,
        analyses: analyses.map((a) => ({ ...a, event_identity: evs.find((e) => e.event_id === a.event_id)?.identity_key ?? null })),
        refs: {
          evidence: Object.fromEntries(
            evidence.map((e) => [e.evidence_id, { ...e, item_ids: byEv.filter((i) => i.linked_evidence_ids.includes(e.evidence_id)).map((i) => i.item_id) }]),
          ),
          quotes: Object.fromEntries(quotes.map((x) => [x.quote_id, x])),
          items,
        },
      };
    },
    async submissions(securityId: string) {
      return rows<UserSubmissions>(
        await db.from("user_submissions").select("*").contains("security_ids", [securityId]).order("submitted_at", { ascending: false }).limit(50),
      );
    },
    async submission(id: string) {
      return one<UserSubmissions>(await db.from("user_submissions").select("*").eq("submission_id", id));
    },
    async submit(_viewer: Viewer, securityId: string, input: SubmissionInput) {
      const r = await db.rpc("submit_user_submission", {
        p_security_id: securityId,
        p_input_kind: input.input_kind,
        p_url: input.url ?? null,
        p_text: input.text ?? null,
        p_user_categories: input.user_categories,
        p_user_note: input.user_note ?? null,
      });
      const x = one<{ submission_id: string; created: boolean; status: string }>(r);
      if (!x) throw new DataError("failure", "no submission returned");
      return x;
    },
    async requestSupplement(_viewer: Viewer, securityId: string, submissionIds: string[], force: boolean) {
      const x = one<{ pipeline_run_id: string; created: boolean }>(
        await db.rpc("request_supplement_run", { p_security_id: securityId, p_submission_ids: submissionIds, p_force: force }),
      );
      if (!x) throw new DataError("failure", "no run returned");
      return x;
    },
    async supplement(runId: string): Promise<SupplementView | null> {
      const run = one<PipelineRuns>(await db.from("pipeline_runs").select("*").eq("pipeline_run_id", runId).eq("mode", "supplement"));
      if (!run) return null;
      const submissions = run.submission_ids.length
        ? rows<UserSubmissions>(await db.from("user_submissions").select("*").in("submission_id", run.submission_ids))
        : [];
      const afterA = one<EventAnalysisVersions>(
        await db.from("event_analysis_versions").select("*").eq("model_versions->>supplement_run_id", runId).order("analysis_version", { ascending: false }).limit(1),
      );
      const beforeA = afterA?.supersedes_analysis_id
        ? one<EventAnalysisVersions>(await db.from("event_analysis_versions").select("*").eq("analysis_id", afterA.supersedes_analysis_id))
        : null;
      const runIds = rows<{ run_id: string }>(await db.from("prediction_runs").select("run_id").eq("trigger_ref", runId)).map((r) => r.run_id);
      const after = runIds.length ? rows<Predictions>(await db.from("predictions").select("*").in("run_id", runIds)) : [];
      const base = run.base_run_id ? one<PipelineRuns>(await db.from("pipeline_runs").select("outputs").eq("pipeline_run_id", run.base_run_id)) : null;
      const baseIds = ((base?.outputs as { prediction_ids?: string[] } | undefined)?.prediction_ids ?? []).slice(0, 20);
      const before = baseIds.length ? rows<Predictions>(await db.from("predictions").select("*").in("prediction_id", baseIds)) : [];
      return { run, submissions, before: { analysis: beforeA, predictions: before }, after: { analysis: afterA, predictions: after } };
    },
    async validity(ids: string[]) {
      if (ids.length === 0) return {};
      const r = rows<Validity & { prediction_id: string }>(
        await db.from("prediction_display_state").select("prediction_id, display_state, superseded_by").in("prediction_id", ids),
      );
      return Object.fromEntries(r.map(({ prediction_id, ...v }) => [prediction_id, v]));
    },
    async events(f: EventFilter) {
      let q = db.from("events").select("*").order("first_seen_at", { ascending: false }).limit(100);
      if (f.progress_status) q = q.eq("progress_status", f.progress_status);
      const evs = rows<Events>(await q);
      if (evs.length === 0) return [];
      const ids = evs.map((e) => e.event_id);
      const links = rows<EventSecurityLinks>(await db.from("event_security_links").select("*").in("event_id", ids));
      const an = rows<EventAnalysisVersions>(
        await db.from("event_analysis_versions").select("*").in("event_id", ids).order("analysis_version"),
      );
      return evs
        .map((e) => ({
          event: e,
          security_ids: links.filter((l) => l.event_id === e.event_id).map((l) => l.security_id),
          latest: an.filter((a) => a.event_id === e.event_id).at(-1) ?? null,
        }))
        .filter((r) => !f.security_id || r.security_ids.includes(f.security_id));
    },
    async event(id: string, version?: number) {
      const e = one<Events>(await db.from("events").select("*").eq("event_id", id));
      if (!e) return null;
      const links = rows<EventSecurityLinks>(await db.from("event_security_links").select("*").eq("event_id", id));
      const milestones = rows<EventMilestones>(
        await db.from("event_milestones").select("*").eq("event_id", id).order("milestone_id"),
      );
      const versions = rows<EventAnalysisVersions>(
        await db.from("event_analysis_versions").select("*").eq("event_id", id).order("analysis_version"),
      );
      const bySec = new Map<string, EventAnalysisVersions>();
      for (const a of versions) if (version === undefined || a.analysis_version === version) bySec.set(a.security_id, a);
      const targets = rows<PredictionTargets>(await db.from("prediction_targets").select("*").eq("event_id", id));
      const predictions = rows<Predictions>(
        await db.from("predictions").select("*").eq("event_id", id).order("published_at", { ascending: false }).limit(200),
      );
      return { event: e, links, milestones, versions, selected: [...bySec.values()], targets, predictions };
    },
    async requestRun(_viewer: Viewer, req: RunRequest) {
      const r = await db.rpc("request_pipeline_run", {
        p_security_ids: req.security_ids,
        p_target_ids: req.target_ids,
        p_mode: req.mode,
        p_as_of: req.as_of ?? null,
        p_reuse_policy: req.reuse_policy,
      });
      const x = one<{ pipeline_run_id: string; created: boolean }>(r);
      if (!x) throw new DataError("failure", "no run returned");
      return x;
    },
    async cancelRun(_viewer: Viewer, id: string) {
      const r = await db.rpc("cancel_pipeline_run", { p_pipeline_run_id: id });
      if (r.error) throw mapError(r.error);
      return String(r.data);
    },
    async run(id: string) {
      const run = one<PipelineRuns>(await db.from("pipeline_runs").select("*").eq("pipeline_run_id", id));
      if (!run) return null;
      const steps = rows<PipelineRunSteps>(
        await db.from("pipeline_run_steps").select("*").eq("pipeline_run_id", id).order("step_no"),
      );
      return { run, steps };
    },
    async runs(limit: number) {
      return rows<PipelineRuns>(await db.from("pipeline_runs").select("*").order("as_of", { ascending: false }).limit(limit));
    },
    async refresh(securityId: string) {
      const x = one<{ job_id: string | null; reused_snapshot_id: string | null }>(
        await db.rpc("request_refresh", { p_security_id: securityId }),
      );
      return x ?? { job_id: null, reused_snapshot_id: null };
    },
    async onboardings() {
      return rows<OnboardingRequests>(await db.from("onboarding_requests").select("*").order("onboarding_id", { ascending: false }));
    },
    async onboarding(id: string) {
      const request = one<OnboardingRequests>(await db.from("onboarding_requests").select("*").eq("onboarding_id", id));
      if (!request) return null;
      const audit = rows<OnboardingAudit>(await db.from("onboarding_audit").select("*").eq("onboarding_id", id).order("at"));
      return { request, audit };
    },
    async createOnboarding(_viewer: Viewer, ticker: string, tier: OnboardingTier) {
      const x = one<{ onboarding_id: string; created: boolean }>(
        await db.rpc("create_onboarding", { p_ticker: ticker, p_target_tier: tier }),
      );
      if (!x) throw new DataError("failure", "no onboarding returned");
      return x;
    },
    async onboardingAction(_viewer: Viewer, id: string, a: OnboardingAction) {
      const call = {
        advance: () => db.rpc("request_onboarding_advance", { p_id: id }),
        block: () => db.rpc("block_onboarding", { p_id: id, p_reason: (a as { reason: string }).reason }),
        unblock: () => db.rpc("unblock_onboarding", { p_id: id }),
        reject: () => db.rpc("reject_onboarding", { p_id: id, p_reason: (a as { reason: string }).reason }),
        waive: () =>
          db.rpc("waive_onboarding_item", {
            p_id: id,
            p_item: (a as { item: string }).item,
            p_reason: (a as { reason: string }).reason,
          }),
        approve_profile: () =>
          db.rpc("approve_onboarding_profile", {
            p_id: id,
            p_profile: (a as { profile: unknown }).profile,
            p_target_tier: (a as { target_tier?: string | null }).target_tier ?? null,
          }),
      }[a.kind];
      const r = await call();
      if (r.error) throw mapError(r.error);
      return { result: r.data === null || r.data === undefined ? null : String(r.data) };
    },
    async sourceHealth() {
      const all = rows<DataSourceHealth>(
        await db.from("data_source_health").select("*").order("checked_at", { ascending: false }).limit(500),
      );
      const latest = new Map<string, DataSourceHealth>();
      for (const h of all) if (!latest.has(h.source_id)) latest.set(h.source_id, h);
      return [...latest.values()].sort((a, b) => a.source_id.localeCompare(b.source_id));
    },
    async jobs(status?: string, limit = 50) {
      let q = db.from("jobs").select("*").order("run_after", { ascending: false }).limit(limit);
      if (status) q = q.eq("status", status);
      const list = rows<Jobs>(await q);
      const all = rows<{ status: string }>(await db.from("jobs").select("status").limit(10000));
      const counts: Record<string, number> = {};
      for (const j of all) counts[j.status] = (counts[j.status] ?? 0) + 1;
      return { counts, rows: list };
    },
    async alerts(openOnly: boolean) {
      let q = db.from("alerts").select("*").order("opened_at", { ascending: false }).limit(200);
      if (openOnly) q = q.is("resolved_at", null);
      return rows<Alerts>(await q);
    },
    async ackAlert(_viewer: Viewer, id: string) {
      const r = await db.rpc("ack_alert", { p_alert_id: id });
      if (r.error) throw mapError(r.error);
      return { acknowledged_at: r.data ? String(r.data) : null };
    },
    async milestoneCandidates(status?: string) {
      let q = db.from("milestone_candidates").select("*").order("proposed_at", { ascending: false }).limit(200);
      if (status) q = q.eq("status", status);
      const cs = rows<MilestoneCandidates>(await q);
      if (cs.length === 0) return [];
      const ds = rows<{ docket_entry_id: string; court: string; case_number: string; entry_no: number; title: string }>(
        await db.from("docket_entries").select("docket_entry_id, court, case_number, entry_no, title").in("docket_entry_id", cs.map((c) => c.docket_entry_id)),
      );
      return cs.map((c) => {
        const d = ds.find((x) => x.docket_entry_id === c.docket_entry_id);
        return { ...c, court: d?.court ?? "—", case_number: d?.case_number ?? "—", entry_no: d?.entry_no ?? 0, title: d?.title ?? "" };
      });
    },
    async reviewCandidate(_viewer: Viewer, id: string, decision: CandidateDecision, eventId?: string, note?: string) {
      const r = await db.rpc("review_milestone_candidate", {
        p_candidate_id: id,
        p_decision: decision,
        p_event_id: eventId ?? null,
        p_note: note ?? null,
      });
      if (r.error) throw mapError(r.error);
      return { milestone_id: r.data ? String(r.data) : null };
    },
    async requeueJob(_viewer: Viewer, id: string) {
      const r = await db.rpc("requeue_dead_job", { p_job_id: id });
      if (r.error) throw mapError(r.error);
      return { status: String(r.data) };
    },
  };
}
