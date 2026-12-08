// View models and the data-source interface of the market pages (DP 2.07; DC §6). Field names come from the
// generated contract types; nothing here redefines a contract field.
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

import type { CollectionQuery, Page } from "../collection.ts";
import type { AdminSource } from "./admin-types.ts";
import type { BackOfficeSource } from "./backoffice-types.ts";
import type { SubmissionInput } from "../submissions.ts";
import type { MoveRangeRow } from "../moverange.ts";
import type { AccuracyRow } from "../accuracy.ts";

import type { Validity } from "../validity.ts";

export type Role = "viewer" | "researcher" | "reviewer" | "admin";
export const ROLE_RANK: Record<Role, number> = { viewer: 1, researcher: 2, reviewer: 3, admin: 4 };

export interface Viewer {
  userId: string;
  role: Role;
  email?: string | null;
}

export interface SecuritySummary {
  security_id: string;
  ticker: string;
  legal_name: string;
  coverage_tier: string;
  snapshot: SecurityStateSnapshots | null;
  snapshot_expired: boolean; // now > snapshot.valid_until (DP 2.22, D-41)
}

export interface PredictionDetail {
  prediction: Predictions;
  run: PredictionRuns | null;
  target: PredictionTargets | null; // event question / condition (DP 2.17-2.18)
  settlements: PredictionSettlements[];
  validity: Validity | null; // derived display_state (DC §3.7), null when not yet published
}

// Forecast vs actual of one security (DP 2.25; D-44): the latest session's rows (forecast + actual curves) and the
// accuracy rollups (session / rolling windows).
export interface FvaView {
  rows: ForecastVsActual[];
  rollups: ForecastAccuracyRollups[];
}

// Step 1 (DP 2.26; D-45): the security's latest collection run (or the one asked for) and one page of its items.
export type CollectionView = Page & { run: CollectionRuns };

// Step 2 (DP 2.26; D-46; DC GET /api/snapshots/{id}/reasoning): the snapshot's event analyses with their reasoning
// traces, and every cited id expanded (evidence -> the collection items that carry it, quotes, items).
export interface ReasoningView {
  snapshot: SecurityStateSnapshots;
  analyses: (EventAnalysisVersions & { event_identity: string | null })[];
  refs: {
    evidence: Record<string, Pick<EventEvidence, "evidence_id" | "claim" | "verification_status"> & { item_ids: string[] }>;
    quotes: Record<string, ReferenceQuotes>;
    items: Record<string, Pick<CollectionItems, "item_id" | "title" | "channel" | "disposition">>;
  };
}

// "Continue analysis" (DP 2.28-2.29; D-48): a supplement run, its submissions, and the analysis / predictions before and after.
export interface SupplementView {
  run: PipelineRuns;
  submissions: UserSubmissions[];
  before: { analysis: EventAnalysisVersions | null; predictions: Predictions[] };
  after: { analysis: EventAnalysisVersions | null; predictions: Predictions[] };
}

export interface EventRow {
  event: Events;
  security_ids: string[];
  latest: EventAnalysisVersions | null;
}

export interface EventDetail {
  event: Events;
  links: EventSecurityLinks[];
  milestones: EventMilestones[];
  versions: EventAnalysisVersions[]; // every published version, oldest first
  selected: EventAnalysisVersions[]; // one per security: the requested version, else the latest
  targets: PredictionTargets[]; // event-outcome questions and conditional targets attached to this event (DP 2.17-2.18)
  predictions: Predictions[]; // every prediction carrying this event_id (outcome, conditional and linked stock reactions)
}

export interface RunDetail {
  run: PipelineRuns;
  steps: PipelineRunSteps[];
}

export type RunMode = "live" | "replay" | "dry_run";
export type ReusePolicy = "reuse_if_unchanged" | "force_recompute";

export interface RunRequest {
  security_ids: string[];
  target_ids: string[];
  mode: RunMode;
  as_of?: string | null;
  reuse_policy: ReusePolicy;
}

export interface PredictionFilter {
  security_id?: string;
  target_id?: string;
  horizon?: "short" | "mid"; // contract-1.0: mid = close_1d / close_5d / close_20d (DP 5.09)
  status?: string;
  limit?: number;
}

// contract-1.0 mid-horizon targets (config/horizon.yaml); close_20d is internal only (roadmap §0A.5)
export const HORIZON_TARGETS = ["close_1d", "close_5d", "close_20d"] as const;
export const HORIZON_ROWS = HORIZON_TARGETS.map((t) => `tgt_${t}_v1`);

export interface EventFilter {
  security_id?: string;
  progress_status?: string;
}

export type OnboardingTier = "pilot" | "batch2" | "peer_only" | "reference";
export const ONBOARDING_TIERS: OnboardingTier[] = ["pilot", "batch2", "peer_only", "reference"];
export const ONBOARDING_STAGES = [
  "draft",
  "profile_review",
  "sources_configured",
  "backfilling",
  "data_validated",
  "training",
  "shadow",
  "active",
] as const;

export interface OnboardingDetail {
  request: OnboardingRequests;
  audit: OnboardingAudit[];
}

export type OnboardingAction =
  | { kind: "advance" }
  | { kind: "block"; reason: string }
  | { kind: "unblock" }
  | { kind: "reject"; reason: string }
  | { kind: "waive"; item: string; reason: string }
  | { kind: "approve_profile"; profile: Record<string, unknown>; target_tier?: OnboardingTier | null };

// contract-1.7 (OQ-97): one row of the stock_headlines view (news headline x security, newest version)
export interface Headline {
  security_id: string;
  doc_id: string;
  doc_version_id: string;
  source_id: string;
  title: string;
  canonical_url: string | null;
  source_published_at: string | null;
  source_published_precision: string | null;
  received_at: string;
  available_at: string;
}

export type DataErrorKind = "timeout" | "failure" | "forbidden" | "invalid" | "not_found" | "unauthenticated";

// DP 2.20: a docket milestone candidate with its docket entry (AC-47)
export type CandidateRow = MilestoneCandidates & { court: string; case_number: string; entry_no: number; title: string };
export type CandidateDecision = "accepted" | "rejected";

export class DataError extends Error {
  kind: DataErrorKind; // a plain field: Node's type stripping (unit tests) has no parameter properties
  constructor(kind: DataErrorKind, message: string) {
    super(message);
    this.kind = kind;
    this.name = "DataError";
  }
}

export interface DataSource extends AdminSource, BackOfficeSource {
  kind: "fixture" | "supabase";
  synthetic: boolean;
  listSecurities(): Promise<SecuritySummary[]>;
  security(ticker: string): Promise<SecuritySummary | null>;
  predictions(f: PredictionFilter): Promise<Predictions[]>;
  prediction(id: string): Promise<PredictionDetail | null>;
  validity(ids: string[]): Promise<Record<string, Validity>>; // display_state per prediction (DP 2.22)
  forecastVsActual(securityId: string): Promise<FvaView>; // DP 2.25
  fvaRow(predictionId: string): Promise<ForecastVsActual | null>; // one forecast's locked path and actual path (replay)
  dailyBars(securityIds: string[], from: string): Promise<DailyBars[]>; // every version since `from` (forecast detail chart)
  benchmark(benchmarkVersionId: string): Promise<BenchmarkVersions | null>;
  headlines(securityId: string, limit: number): Promise<Headline[]>; // contract-1.7: newest first (researcher+ via RLS)
  moveRanges(securityId: string, limit: number): Promise<MoveRangeRow[]>; // OQ-106: mv-0.1 shadow ranges + settled actual (researcher+ via RLS)
  accuracyRows(): Promise<AccuracyRow[]>; // OQ-109: every published daily-horizon forecast + reporting settlement (researcher+ via RLS)
  collection(securityId: string, q: CollectionQuery, runId?: string): Promise<CollectionView | null>; // DP 2.26
  reasoning(snapshotId: string): Promise<ReasoningView | null>; // DP 2.26
  submissions(securityId: string): Promise<UserSubmissions[]>; // DP 2.29: own (viewer) / all (researcher+)
  submission(id: string): Promise<UserSubmissions | null>;
  submit(viewer: Viewer, securityId: string, input: SubmissionInput): Promise<{ submission_id: string; created: boolean; status: string }>;
  requestSupplement(viewer: Viewer, securityId: string, submissionIds: string[], force: boolean): Promise<{ pipeline_run_id: string; created: boolean }>;
  supplement(runId: string): Promise<SupplementView | null>;
  events(f: EventFilter): Promise<EventRow[]>;
  event(id: string, version?: number): Promise<EventDetail | null>;
  requestRun(viewer: Viewer, req: RunRequest): Promise<{ pipeline_run_id: string; created: boolean }>;
  cancelRun(viewer: Viewer, id: string): Promise<string>;
  run(id: string): Promise<RunDetail | null>;
  runs(limit: number): Promise<PipelineRuns[]>;
  refresh(securityId: string): Promise<{ job_id: string | null; reused_snapshot_id: string | null }>;
  onboardings(): Promise<OnboardingRequests[]>;
  onboarding(id: string): Promise<OnboardingDetail | null>;
  createOnboarding(viewer: Viewer, ticker: string, tier: OnboardingTier): Promise<{ onboarding_id: string; created: boolean }>;
  onboardingAction(viewer: Viewer, id: string, action: OnboardingAction): Promise<{ result: string | null }>;
  sourceHealth(): Promise<DataSourceHealth[]>; // latest row per source
  jobs(status?: string, limit?: number): Promise<{ counts: Record<string, number>; rows: Jobs[] }>;
  alerts(openOnly: boolean): Promise<Alerts[]>;
  milestoneCandidates(status?: string): Promise<CandidateRow[]>;
  reviewCandidate(viewer: Viewer, id: string, decision: CandidateDecision, eventId?: string, note?: string): Promise<{ milestone_id: string | null }>;
  ackAlert(viewer: Viewer, id: string): Promise<{ acknowledged_at: string | null }>;
  requeueJob(viewer: Viewer, id: string): Promise<{ status: string }>;
}

// Targets the one-click run offers (DC target_id values; the to-close / next-session ones abstain until their
// models exist, OQ-57).
export const RUN_TARGETS = ["regular_60m", "regular_60m_move", "regular_to_close", "next_regular_session"] as const;

export const STEP_LABELS: Record<string, string> = {
  collect_evidence: "Collect evidence",
  verify_dedupe: "Verify & dedupe",
  analyze_events: "Analyze events",
  build_snapshot: "Security snapshot",
  readiness_check: "Readiness check",
  infer: "Inference",
  publish: "Publish",
  schedule_settlement: "Schedule settlement",
};
