// Fixture data source (DP 2.07: "the front end may start from the contracts examples"). SYNTHETIC / fictional only: built from
// packages/contracts/examples, varied per pilot security. Used for local development and the e2e tests; pipeline
// runs are simulated in memory (steps advance on a timer) so the one-click run page can be exercised end to end.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import type {
  CollectionItems,
  EventAnalysisVersions,
  EventMilestones,
  Events,
  EventSecurityLinks,
  PipelineRuns,
  PipelineRunSteps,
  PredictionSettlements,
  Predictions,
  PredictionTargets,
  SecurityStateSnapshots,
} from "contracts";

import { caseFixture, reviewFixture } from "./fixture-dockets.ts";
import { dealFixture } from "./fixture-events.ts";
import { fvaFixture, replayFvaRows } from "./fixture-fva.ts";
import { fixtureBenchmark, fixtureDailyBars, fixtureHeadlines, fixtureMoveRanges } from "./fixture-bars.ts";
import { fixtureAccuracyRows } from "./fixture-accuracy.ts";
import { asOf } from "../accuracy.ts";
import { collectionFixture, reasoningFixture } from "./fixture-collection.ts";
import { afterAnalysis, afterPredictions, createSubmission, terminalAt, viewSubmission } from "./fixture-submissions.ts";
import type { SubRecord } from "./fixture-submissions.ts";
import { continuable } from "../submissions.ts";
import { page as collectionPage } from "../collection.ts";

import { createOnboarding, detail, onboardingAction, seedOnboardings } from "./fixture-onboarding.ts";
import { buildAdmin, fixtureAdmin } from "./fixture-admin.ts";
import { buildBackOffice, fixtureBackOffice } from "./fixture-backoffice.ts";
import type { BackOfficeStore } from "./fixture-backoffice.ts";
import type { AdminStore } from "./fixture-admin.ts";
import { ack, buildOps, requeue } from "./fixture-ops.ts";
import type { OpsStore } from "./fixture-ops.ts";
import type { OnbStore } from "./fixture-onboarding.ts";
import { displayStates, snapshotExpired } from "../validity.ts";
import { DataError, HORIZON_ROWS, ROLE_RANK, STEP_LABELS } from "./types.ts";
import type {
  CandidateRow,
  CollectionView,
  SupplementView,
  DataSource,
  ReasoningView,
  FvaView,
  EventDetail,
  EventFilter,
  EventRow,
  PredictionDetail,
  PredictionFilter,
  RunDetail,
  RunRequest,
  SecuritySummary,
  Viewer,
} from "./types.ts";

function examplesDir(): string {
  let d = process.cwd();
  for (let i = 0; i < 6; i++) {
    const p = path.join(d, "packages", "contracts", "examples");
    if (existsSync(p)) return p;
    d = path.dirname(d);
  }
  throw new Error("packages/contracts/examples not found");
}

function ex<T>(name: string): T {
  return JSON.parse(readFileSync(path.join(examplesDir(), `${name}.json`), "utf8")) as T;
}

const PILOT: { ticker: string; legal_name: string; day: number; rel: number; quality: string }[] = [
  { ticker: "NVDA", legal_name: "NVIDIA Corporation", day: 0.61, rel: 0.22, quality: "ok" },
  { ticker: "AMD", legal_name: "Advanced Micro Devices, Inc.", day: -0.84, rel: -1.12, quality: "ok" },
  { ticker: "AVGO", legal_name: "Broadcom Inc.", day: 0.35, rel: -0.04, quality: "partial" },
  { ticker: "MU", legal_name: "Micron Technology, Inc.", day: 1.48, rel: 1.09, quality: "stale" },
];

interface Store {
  securities: SecuritySummary[];
  predictions: Predictions[];
  settlements: PredictionSettlements[];
  events: Events[];
  links: EventSecurityLinks[];
  analyses: EventAnalysisVersions[];
  milestones: EventMilestones[];
  targets: PredictionTargets[];
  candidates: CandidateRow[];
  runs: Map<string, { run: PipelineRuns; createdMs: number; cancelledAtStep: number | null }>;
  onb: OnbStore["onb"];
  ops: OpsStore;
  collections: Map<string, ReturnType<typeof collectionFixture>>; // security_id -> run + items (DP 2.26)
  reasoning: Map<string, ReasoningView>; // snapshot_id -> step 2 view
  subs: Map<string, SubRecord>; // user submissions (DP 2.27-2.29)
  subItems: CollectionItems[]; // their collection items (own runs, never in a security's step-1 counts)
  admin: AdminStore; // training back office (DP 3.01-3.07)
  backoffice: BackOfficeStore; // review queue, drift, report, access, audit, compliance (DP 3.10-3.13, 3.15)
}

function build(): Store {
  const snap0 = ex<SecurityStateSnapshots>("security_state_snapshots.ex81_nvda_plain_day");
  const p60 = ex<Predictions>("predictions.ex81_nvda_regular_60m");
  const pmove = ex<Predictions>("predictions.ex81_nvda_regular_60m_move");
  const pevent = ex<Predictions>("predictions.ex82_nvda_regular_60m_event");
  const stl = ex<PredictionSettlements>("prediction_settlements.ex81_nvda_regular_60m");
  const securities: SecuritySummary[] = PILOT.map((p) => {
    const k = p.ticker.toLowerCase();
    const stale = p.quality === "stale";
    // AVGO's latest snapshot is an older one past its valid_until at the fixture clock (DP 2.22: "Expired")
    const old = p.ticker === "AVGO";
    const snapshot: SecurityStateSnapshots = {
      ...snap0,
      ...(old
        ? {
            analysis_as_of: "2026-12-01T15:05:00.000Z",
            published_at: "2026-12-01T15:05:00.600Z",
            valid_until: "2026-12-01T15:15:00.000Z",
          }
        : {}),
      snapshot_id: `snap_${k}_20261201_${old ? "1505" : "1520"}`,
      security_id: `sec_${k}`,
      benchmark_version_id: `bmv_semis_peer_ex_${k}_v1`,
      day_return_pct: p.day,
      day_relative_pp: p.quality === "partial" ? null : p.rel,
      data_quality: p.quality as SecurityStateSnapshots["data_quality"],
      run_state: (p.quality === "ok" ? "complete" : "degraded") as SecurityStateSnapshots["run_state"],
      quality_issues: stale
        ? [{ issue: "stale_quotes", lag_s: 95 }]
        : p.quality === "partial"
          ? [{ issue: "benchmark_unavailable" }]
          : [],
      last_valid_at: stale ? "2026-12-01T15:10:00.600Z" : old ? "2026-12-01T15:00:00.600Z" : snap0.last_valid_at,
      // same wording as config/snapshot.yaml summary templates
      explanation_summary:
        p.quality === "partial"
          ? "No new catalyst found in the monitored sources; the benchmark cannot be computed, so only the absolute move is shown."
          : `No new catalyst found in the monitored sources; no stock-specific cause found for the ${p.rel > 0 ? "+" : ""}${p.rel.toFixed(2)}pp relative move.`,
      dedupe_key: `sec_${k}|2026-12-01T15:18:44Z|2026-12-01T15:19:59Z`,
      // DP 2.26: NVDA's snapshot carries one event analysis with a reasoning trace (SYNTHETIC)
      ...(p.ticker === "NVDA"
        ? {
            event_analysis_ids: ["eav_fx_nvda_20261201_1520"],
            new_catalyst_found: true,
            explanation_summary: "Export control rule text published (fictional); +0.22pp relative, most of the gain is a sector-wide move.",
          }
        : {}),
    };
    return { security_id: `sec_${k}`, ticker: p.ticker, legal_name: p.legal_name, coverage_tier: "pilot", snapshot, snapshot_expired: false };
  });
  const predictions: Predictions[] = [];
  for (const p of PILOT) {
    const k = p.ticker.toLowerCase();
    for (const base of [p60, pmove]) {
      predictions.push({
        ...base,
        prediction_id: base.prediction_id.replace("nvda", k),
        run_id: base.run_id.replace("nvda", k),
        security_id: `sec_${k}`,
      });
    }
  }
  // DP 2.22 fixtures: a revised AMD forecast (the original is superseded) and an older MU forecast past its
  // valid_until that has not been settled yet (expired). SYNTHETIC.
  // (the examples are settled; these three are still open, so their state comes from revision / valid_until)
  const amd = predictions.find((x) => x.prediction_id === "pred_amd_20261201_1520_60m")!;
  amd.status = "published";
  predictions.push({
    ...amd,
    prediction_id: "pred_amd_20261201_1521_60m_r2",
    supersedes_prediction_id: amd.prediction_id,
    is_primary: false,
    published_at: "2026-12-01T15:21:00.800Z",
    valid_until: "2026-12-01T16:21:02.000Z",
    probabilities: { outperform: 0.24, flat: 0.41, underperform: 0.35 },
  } as Predictions);
  predictions.push({
    ...p60,
    prediction_id: "pred_mu_20261201_1410_60m",
    run_id: "run_mu_20261201_1410",
    security_id: "sec_mu",
    status: "published",
    published_at: "2026-12-01T14:10:00.800Z",
    valid_until: "2026-12-01T15:10:02.000Z",
  } as Predictions);
  predictions.push(pevent);
  // DP 5.09 · mid-horizon forecasts at the 16:30 slot (sched-0.2), SYNTHETIC: the models are not approved, so they are
  // internal ("model in validation"); the window starts at the next official close
  for (const [t, end, probs] of [
    ["close_1d", "2026-12-03T21:00:00.000Z", { outperform: 0.41, flat: 0.22, underperform: 0.37 }],
    ["close_5d", "2026-12-09T21:00:00.000Z", { outperform: 0.46, flat: 0.19, underperform: 0.35 }],
  ] as const) {
    predictions.push({
      ...p60,
      prediction_id: `pred_nvda_20261201_1630_${t}`,
      run_id: `run_nvda_20261201_1630_${t}`,
      target_row_id: `tgt_${t}_v1`,
      status: "published",
      display_tier: "internal_shadow",
      is_primary: true,
      sampling_rule: "schedule_slot",
      schedule_slot_id: "s1630_horizon",
      schedule_version: "sched-0.2",
      scheduled_for: "2026-12-01T21:30:00.000Z",
      published_at: "2026-12-01T21:30:00.000Z",
      valid_until: "2026-12-02T21:00:00.000Z",
      target_end_at: end,
      t0_quote_id: null,
      t0_benchmark_quote_ids: [],
      probabilities: { ...probs },
      predicted_class: "outperform",
      interval: t === "close_5d" ? { unit: "relative_pp", method: "sigma_h_multipliers", quantiles: { p10: -4.1, p50: 0.2, p90: 4.4 } } : null,
      supersedes_prediction_id: null,
    } as Predictions);
  }
  const deal = dealFixture();
  const lit = caseFixture();
  const collections = new Map(PILOT.map((p) => [`sec_${p.ticker.toLowerCase()}`, collectionFixture(p.ticker, p.ticker === "NVDA" ? 540 : 36)]));
  const nvda = securities.find((x) => x.ticker === "NVDA")!.snapshot!;
  const reasoning = new Map([
    [nvda.snapshot_id, reasoningFixture(nvda, ex<EventAnalysisVersions>("event_analysis_versions.ex82_nvda_flash"), collections.get("sec_nvda")!.items)],
  ]);
  predictions.push(...deal.predictions);
  return {
    securities,
    predictions,
    settlements: [stl, ...deal.settlements],
    events: [ex<Events>("events.ex82_policy_export"), deal.event, lit.event],
    links: [...["nvda", "amd", "mu"].map((k) => ex<EventSecurityLinks>(`event_security_links.ex82_${k}`)), ...deal.links, ...lit.links],
    analyses: [ex<EventAnalysisVersions>("event_analysis_versions.ex82_nvda_flash"), ...deal.analyses],
    milestones: deal.milestones,
    targets: deal.targets,
    candidates: lit.candidates,
    runs: new Map(),
    onb: (() => {
      const o: OnbStore = { onb: new Map() };
      seedOnboardings(o); // SYNTHETIC finished MRVL request (DP 3.09)
      return o.onb;
    })(),
    ops: buildOps(),
    collections,
    reasoning,
    subs: new Map(),
    subItems: [],
    admin: buildAdmin(),
    backoffice: buildBackOffice(),
  };
}

const g = globalThis as unknown as { __baamFixture?: Store };
function store(): Store {
  if (!g.__baamFixture) g.__baamFixture = build();
  return g.__baamFixture;
}

export function resetFixture(): void {
  g.__baamFixture = build();
}

const STEPS = Object.keys(STEP_LABELS);
const stepMs = (): number => Number(process.env.FIXTURE_STEP_MS ?? 600);

function progress(entry: { run: PipelineRuns; createdMs: number; cancelledAtStep: number | null }, now: number): RunDetail {
  const per = stepMs();
  const elapsed = Math.max(0, now - entry.createdMs);
  const doneByTime = Math.floor(elapsed / per) - 1; // the first interval is the queue wait
  const n = STEPS.length;
  const run = { ...entry.run };
  const stop = entry.cancelledAtStep;
  const steps: PipelineRunSteps[] = [];
  entry.run.security_ids.forEach((sec, si) => {
    STEPS.forEach((step, i) => {
      const k = si * n + i;
      let status: PipelineRunSteps["status"] = "pending";
      if (stop !== null && k >= stop) status = "skipped";
      else if (k < doneByTime) status = i < 3 ? "skipped" : "succeeded"; // no evidence sources in the fixture
      else if (k === doneByTime) status = "running";
      steps.push({
        pipeline_run_id: run.pipeline_run_id,
        step_no: k + 1,
        step: step as PipelineRunSteps["step"],
        security_id: sec,
        status,
        attempt: status === "pending" ? 0 : 1,
        detail: status === "skipped" && stop !== null && k >= stop ? { reason: "cancelled" } : {},
      } as PipelineRunSteps);
    });
  });
  if (stop !== null) run.status = "cancelled";
  else if (doneByTime < 0) run.status = "queued";
  else if (doneByTime < steps.length) run.status = "running";
  else {
    run.status = "succeeded";
    run.outputs = { reused: false, synthetic: true, prediction_ids: [], abstained: [] };
  }
  return { run, steps };
}

// The fixture data is dated 2026-12-01, so validity is judged at a fixed synthetic clock, not the real time
// (overridable with the fixture_now cookie / FIXTURE_NOW).
export const FIXTURE_NOW = "2026-12-01T15:22:00.000Z";

export function fixtureSource(now: () => number = Date.now, clock: string = FIXTURE_NOW): DataSource {
  const s = store();
  const at = Date.parse(clock);
  const withExpiry = (x: SecuritySummary): SecuritySummary => ({ ...x, snapshot_expired: snapshotExpired(x.snapshot, at) });
  return {
    ...fixtureAdmin(s.admin),
    ...fixtureBackOffice(s.backoffice, s.admin),
    kind: "fixture",
    synthetic: true,
    async listSecurities() {
      return s.securities.map(withExpiry);
    },
    async security(ticker: string) {
      const x = s.securities.find((v) => v.ticker.toLowerCase() === ticker.toLowerCase());
      return x ? withExpiry(x) : null;
    },
    async dailyBars(securityIds: string[], from: string) {
      return fixtureDailyBars().filter((b) => securityIds.includes(b.security_id) && b.session_date >= from);
    },
    async headlines(securityId: string, limit: number) {
      // never a headline received after the fixture clock
      return fixtureHeadlines().filter((h) => h.security_id === securityId && Date.parse(h.received_at) <= at).slice(0, limit);
    },
    async moveRanges(securityId: string, limit: number) {
      // shadow rows are researcher+ (RLS on the real source); never one published after the fixture clock
      return fixtureMoveRanges().filter((r) => securityId === "sec_nvda" && Date.parse(r.published_at ?? "") <= at).slice(0, limit);
    },
    async accuracyRows() {
      // judged at the fixture clock: no forecast published, and no settlement written, after it (OQ-109)
      return asOf(fixtureAccuracyRows(), at);
    },
    async benchmark(benchmarkVersionId: string) {
      return fixtureBenchmark(benchmarkVersionId);
    },
    async fvaRow(predictionId: string) {
      return [...fvaFixture(s.securities.map((x) => x.security_id)).rows, ...replayFvaRows()].find((r) => r.prediction_id === predictionId) ?? null;
    },
    async forecastVsActual(securityId: string): Promise<FvaView> {
      const f = fvaFixture(s.securities.map((x) => x.security_id));
      return { rows: f.rows.filter((r) => r.security_id === securityId), rollups: f.rollups.filter((r) => r.security_id === securityId) };
    },
    async collection(securityId: string, q, runId?: string): Promise<CollectionView | null> {
      const c = s.collections.get(securityId);
      if (!c || (runId && c.run.collection_run_id !== runId)) return null;
      return { run: c.run, ...collectionPage(c.items, q) };
    },
    async reasoning(snapshotId: string) {
      const x = s.securities.find((v) => v.snapshot?.snapshot_id === snapshotId);
      if (!x?.snapshot) return null;
      return s.reasoning.get(snapshotId) ?? { snapshot: x.snapshot, analyses: [], refs: { evidence: {}, quotes: {}, items: {} } };
    },
    async submissions(securityId: string) {
      return [...s.subs.values()]
        .filter((r) => r.sub.security_ids.includes(securityId))
        .map((r) => viewSubmission(r, now(), stepMs()))
        .reverse();
    },
    async submission(id: string) {
      const r = s.subs.get(id);
      return r ? viewSubmission(r, now(), stepMs()) : null;
    },
    async submit(viewer, securityId, input) {
      const c = s.collections.get(securityId);
      if (!c) throw new DataError("invalid", "unknown or non-covered security");
      return createSubmission(s.subs, c.items, s.subItems, viewer, securityId, input, now(), clock);
    },
    async requestSupplement(viewer, securityId, ids, force) {
      const t = now();
      if (ids.length === 0) throw new DataError("invalid", "submissions required");
      for (const id of ids) {
        const r = s.subs.get(id);
        if (!r || !r.sub.security_ids.includes(securityId) || (r.sub.submitted_by !== viewer.userId && ROLE_RANK[viewer.role] < ROLE_RANK.researcher))
          throw new DataError("invalid", "unknown submission");
        const v = continuable(viewSubmission(r, t, stepMs()), force);
        if (!v.ok) throw new DataError("invalid", `cannot continue with ${id}: ${v.why}`);
      }
      for (const e of s.runs.values()) {
        const st = progress(e, t).run.status;
        if (e.run.mode === "supplement" && e.run.requested_by === viewer.userId && e.run.security_ids.includes(securityId) && t - e.createdMs < 120_000 && st !== "failed" && st !== "cancelled")
          return { pipeline_run_id: e.run.pipeline_run_id, created: false }; // one per user per security per 2 minutes (D-48)
      }
      const id = `pr_FIXTURE${String(s.runs.size + 1).padStart(4, "0")}`;
      const run: PipelineRuns = {
        pipeline_run_id: id,
        security_ids: [securityId],
        target_ids: ["regular_60m", "regular_60m_move"],
        trigger_type: "user_supplement",
        requested_by: viewer.userId,
        mode: "supplement",
        base_run_id: `pr_FIXTURE_BASE_${securityId}`,
        submission_ids: ids,
        as_of: new Date(t).toISOString(),
        status: "queued",
        reuse_policy: "force_recompute",
        outputs: {},
        sla_ms: 30000,
        idempotency_key: `supplement|${securityId}|${viewer.userId}|${t}`,
      };
      s.runs.set(id, { run, createdMs: t, cancelledAtStep: null });
      for (const sid of ids) s.subs.get(sid)!.sub.supplement_run_id = id;
      return { pipeline_run_id: id, created: true };
    },
    async supplement(runId: string): Promise<SupplementView | null> {
      const e = s.runs.get(runId);
      if (!e || e.run.mode !== "supplement") return null;
      const d = progress(e, now());
      const sec = e.run.security_ids[0];
      const subs = e.run.submission_ids.map((x) => s.subs.get(x)).filter((r): r is SubRecord => !!r && terminalAt(r, now(), stepMs())).map((r) => r.sub);
      const snap = s.securities.find((x) => x.security_id === sec)?.snapshot;
      const beforeA = (snap && s.reasoning.get(snap.snapshot_id)?.analyses[0]) || null;
      const beforeP = s.predictions.filter((p) => p.security_id === sec && !p.supersedes_prediction_id && p.target_row_id.startsWith("tgt_regular_60m")).slice(0, 2);
      const done = d.run.status === "succeeded" || d.run.status === "partial";
      const titles = Object.fromEntries(subs.map((x) => [x.submission_id, s.subItems.find((i) => i.item_id === x.item_id)?.title ?? x.submission_id]));
      return {
        run: done ? { ...d.run, outputs: { ...d.run.outputs, base_run_id: e.run.base_run_id, submission_ids: e.run.submission_ids } } : d.run,
        submissions: subs,
        before: { analysis: beforeA, predictions: beforeP },
        after: done
          ? { analysis: beforeA ? afterAnalysis(beforeA, subs, titles, runId) : null, predictions: afterPredictions(beforeP, subs, runId) }
          : { analysis: null, predictions: [] },
      };
    },
    async validity(ids: string[]) {
      const all = displayStates(s.predictions, at);
      return Object.fromEntries(ids.filter((i) => all.has(i)).map((i) => [i, all.get(i)!]));
    },
    async predictions(f: PredictionFilter) {
      return s.predictions
        .filter((p) => !f.security_id || p.security_id === f.security_id)
        .filter((p) => !f.target_id || p.target_row_id === `tgt_${f.target_id}_v1`)
        .filter((p) => !f.horizon || (f.horizon === "mid") === HORIZON_ROWS.includes(p.target_row_id))
        .filter((p) => !f.status || p.status === f.status)
        .slice(0, f.limit ?? 100);
    },
    async prediction(id: string): Promise<PredictionDetail | null> {
      const p = s.predictions.find((x) => x.prediction_id === id);
      if (!p) return null;
      const target = s.targets.find((t) => t.target_row_id === p.target_row_id) ?? null;
      const validity = displayStates(s.predictions, at).get(id) ?? null;
      return { prediction: p, run: null, target, settlements: s.settlements.filter((x) => x.prediction_id === id), validity };
    },
    async events(f: EventFilter): Promise<EventRow[]> {
      return s.events
        .filter((e) => !f.progress_status || e.progress_status === f.progress_status)
        .map((e) => ({
          event: e,
          security_ids: s.links.filter((l) => l.event_id === e.event_id).map((l) => l.security_id),
          latest: s.analyses.filter((a) => a.event_id === e.event_id).at(-1) ?? null,
        }))
        .filter((r) => !f.security_id || r.security_ids.includes(f.security_id));
    },
    async event(id: string, version?: number): Promise<EventDetail | null> {
      const e = s.events.find((x) => x.event_id === id);
      if (!e) return null;
      const versions = s.analyses.filter((a) => a.event_id === id);
      const bySec = new Map<string, EventAnalysisVersions>();
      for (const a of versions) if (version === undefined || a.analysis_version === version) bySec.set(a.security_id, a);
      return {
        event: e,
        links: s.links.filter((l) => l.event_id === id),
        milestones: s.milestones.filter((m) => m.event_id === id),
        versions,
        selected: [...bySec.values()],
        targets: s.targets.filter((t) => t.event_id === id),
        predictions: s.predictions.filter((p) => p.event_id === id),
      };
    },
    async requestRun(viewer: Viewer, req: RunRequest) {
      if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher && (req.mode !== "live" || req.reuse_policy !== "reuse_if_unchanged"))
        throw new DataError("forbidden", "viewer may only run live + reuse_if_unchanged");
      const t = now();
      const key = [[...req.security_ids].sort().join(","), [...req.target_ids].sort().join(","), req.mode, req.reuse_policy, viewer.userId].join("|");
      for (const e of s.runs.values()) {
        const k2 = [[...e.run.security_ids].sort().join(","), [...e.run.target_ids].sort().join(","), e.run.mode, e.run.reuse_policy, e.run.requested_by].join("|");
        const st = progress(e, t).run.status;
        if (k2 === key && t - e.createdMs < 60_000 && st !== "failed" && st !== "cancelled")
          return { pipeline_run_id: e.run.pipeline_run_id, created: false }; // AC-35
      }
      const id = `pr_FIXTURE${String(s.runs.size + 1).padStart(4, "0")}`;
      const run: PipelineRuns = {
        pipeline_run_id: id,
        security_ids: req.security_ids,
        target_ids: req.target_ids as PipelineRuns["target_ids"],
        trigger_type: "on_demand",
        requested_by: viewer.userId,
        mode: req.mode,
        submission_ids: [],
        as_of: req.mode === "live" || !req.as_of ? new Date(t).toISOString() : req.as_of,
        status: "queued",
        reuse_policy: req.reuse_policy,
        outputs: {},
        sla_ms: 90000,
        idempotency_key: `${key}|${t}`,
      };
      s.runs.set(id, { run, createdMs: t, cancelledAtStep: null });
      return { pipeline_run_id: id, created: true };
    },
    async cancelRun(viewer: Viewer, id: string) {
      const e = s.runs.get(id);
      if (!e) throw new DataError("not_found", id);
      if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher && e.run.requested_by !== viewer.userId)
        throw new DataError("forbidden", "not your run");
      const cur = progress(e, now());
      if (cur.run.status === "queued" || cur.run.status === "running") {
        e.cancelledAtStep = Math.max(0, cur.steps.findIndex((x) => x.status === "running" || x.status === "pending"));
        return "cancelled";
      }
      return cur.run.status;
    },
    async run(id: string) {
      const e = s.runs.get(id);
      return e ? progress(e, now()) : null;
    },
    async runs(limit: number) {
      return [...s.runs.values()]
        .map((e) => progress(e, now()).run)
        .reverse()
        .slice(0, limit);
    },
    async refresh(securityId: string) {
      const x = s.securities.find((v) => v.security_id === securityId);
      if (!x) throw new DataError("invalid", "unknown security");
      return x.snapshot?.data_quality === "ok"
        ? { job_id: null, reused_snapshot_id: x.snapshot.snapshot_id }
        : { job_id: `job_FIXTURE_${securityId}`, reused_snapshot_id: null };
    },
    async onboardings() {
      return [...s.onb.values()].map((e) => e.req).reverse();
    },
    async onboarding(id: string) {
      return detail(s, id);
    },
    async createOnboarding(viewer, ticker, tier) {
      return createOnboarding(s, viewer, ticker, tier);
    },
    async onboardingAction(viewer, id, action) {
      return onboardingAction(s, viewer, id, action);
    },
    async sourceHealth() {
      return s.ops.health;
    },
    async jobs(status?: string, limit = 50) {
      const counts: Record<string, number> = {};
      for (const j of s.ops.jobs) counts[j.status] = (counts[j.status] ?? 0) + 1;
      return { counts, rows: s.ops.jobs.filter((j) => !status || j.status === status).slice(0, limit) };
    },
    async alerts(openOnly: boolean) {
      return s.ops.alerts.filter((a) => !openOnly || !a.resolved_at);
    },
    async ackAlert(viewer, id) {
      return ack(s.ops, viewer, id);
    },
    async milestoneCandidates(status?: string) {
      return s.candidates.filter((c) => !status || c.status === status);
    },
    async reviewCandidate(viewer, id, decision, eventId, note) {
      return reviewFixture(s.candidates, s.milestones, viewer, id, decision, eventId, note);
    },
    async requeueJob(viewer, id) {
      return requeue(s.ops, viewer, id);
    },
  };
}
