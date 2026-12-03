// Back office view models (DP 3.10-3.13, 3.15; DC §3.7b, §3.8, §3.10a; contract-0.7.9). Table rows keep the
// contract's field names; the report's group shapes are the ones sr.eval.residuals writes.
import type {
  BacktestRuns,
  PaperPositions,
  SignalDefinitions,
  SignalPerformance,
  Signals,
  AccessGrants,
  AccessInvitations,
  AudienceAssessments,
  ComplianceRuns,
  DriftChecks,
  ErrorReviewItems,
  ErrorReviews,
  FvaReports,
  ModelDeployments,
} from "contracts";

import type { Viewer } from "./types.ts";

export type Audience = ModelDeployments["audience"];
export type FvaTarget = "regular_60m" | "regular_60m_move";

export interface GroupRow {
  key: string;
  n_settled: number;
  n_sessions: number;
  enough: boolean; // false: n < 30, counts only (never flagged)
  hit_rate: number | null;
  brier: number | null;
  bss_class_frequency: number | null;
  coverage_p80: number | null;
  coverage_p90: number | null;
  mean_width_pp: number | null;
  residual: number | null;
  residual_ci95: [number | null, number | null] | null;
  residual_kind: "confidence_minus_accuracy" | "abs_move_minus_p50_pp";
  calibration_gap: number | null;
  flags?: string[];
}

export interface CalibrationBin {
  p_low: number;
  p_high: number;
  n: number;
  mean_forecast: number | null;
  observed: number | null;
}

export interface SlotCalibration {
  slot: string;
  n: number;
  bins: CalibrationBin[];
  gap: number | null;
  enough: boolean;
}

export interface ReportFlag {
  dim: string;
  key: string;
  kind: "calibration_gap" | "residual_bias";
  residual: number | null;
  residual_ci95: [number | null, number | null] | null;
  calibration_gap: number | null;
  n: number;
}

export interface DriftGroup {
  dim: string;
  key: string;
  result: string;
  diff: number | null;
  ci95: [number, number] | null;
  flagged: boolean;
  recent: { n: number; n_sessions: number; value: number | null };
}

export interface ReviewRow {
  item: ErrorReviewItems;
  latest: ErrorReviews | null;
  n_reviews: number;
}

export interface FvaBackOffice {
  target: FvaTarget;
  report: FvaReports | null;
  drift: DriftChecks[]; // newest first
  queue: ReviewRow[];
}

export interface AuditRow {
  source: "audit_log" | "onboarding_audit" | "model_review_events" | "alerts";
  id: string;
  actor: string | null;
  action: string;
  object_type: string;
  object_id: string;
  at: string;
  detail: Record<string, unknown>;
}

export interface AccessView {
  invitations: AccessInvitations[];
  current: AccessGrants[]; // latest grant per account
  history: AccessGrants[];
  deployments: ModelDeployments[]; // active ones (visibility levels)
  assessments: AudienceAssessments[]; // latest per model
}

export type ErrorCause = ErrorReviews["cause"];
export type FollowUp = ErrorReviews["follow_up"];

// Phase 6 signals board (DP 6.09; contract-1.1). Read only: the lifecycle runs through `sr signals` and the database.
export interface SignalBoardRow {
  definition: SignalDefinitions;
  backtest: BacktestRuns | null; // latest
  backtestDaily: SignalPerformance[]; // its daily equity
  paperDaily: SignalPerformance[];
  positions: PaperPositions[]; // open + latest closed
  recent: Signals[];
}

export interface BackOfficeSource {
  signalBoard(): Promise<SignalBoardRow[]>;
  fvaBackOffice(target: FvaTarget): Promise<FvaBackOffice>;
  tagReview(viewer: Viewer, itemId: string, cause: ErrorCause, followUp: FollowUp, note?: string): Promise<{ review_id: string }>;
  auditTrail(limit?: number): Promise<AuditRow[]>;
  complianceRuns(limit?: number): Promise<ComplianceRuns[]>;
  access(): Promise<AccessView>;
  invite(viewer: Viewer, email: string, role: string, audience: Audience, note?: string): Promise<{ invitation_id: string }>;
  changeAccess(viewer: Viewer, userId: string, role: string, audience: Audience, reason: string): Promise<{ grant_id: string }>;
  revokeAccess(viewer: Viewer, userId: string, reason: string): Promise<{ grant_id: string }>;
  setAudience(viewer: Viewer, deploymentId: string, audience: Audience, slices: string[], note: string): Promise<{ deployment_id: string }>;
}

export const AUDIENCE_LABEL: Record<string, string> = {
  internal: "Research only (not open)",
  selected_v1: "Tier v1 · evidence + expected move",
  selected_v2: "Tier v2 · direction probability (passing slices)",
  selected_v3: "Tier v3 · other targets",
};

export const TARGET_LEVEL: Record<string, Audience> = {
  regular_60m_move: "selected_v1",
  regular_60m: "selected_v2",
  regular_to_close: "selected_v3",
  next_regular_session: "selected_v3",
};

export const CAUSE_LABEL: Record<ErrorCause, string> = {
  news_missed: "News missed",
  time_misaligned: "Time misaligned",
  benchmark_issue: "Benchmark issue",
  data_delay: "Data delay",
  wrong_attribution: "Wrong event attribution",
  regime_shift: "Market regime shift",
  true_surprise: "True surprise",
  other: "Other (note required)",
};

export const FOLLOW_UP_LABEL: Record<FollowUp, string> = {
  none: "None",
  data_fix: "Data fix",
  extraction_fix: "Extraction fix",
  event_taxonomy: "Extend event taxonomy",
  llm_eval_sample: "Add to LLM eval set",
  feature_candidate: "Feature candidate",
  calibration_review: "Calibration review",
};

export const CHECK_LABEL: Record<string, string> = {
  restricted_cited_in_viewer_content: "Analysis readable on everyday pages cites non-public evidence",
  public_evidence_not_display_licensed: "Source license of public evidence does not allow display",
  restricted_in_features: "A forecast used an event backed only by restricted evidence",
  restricted_submission_visible: "A user submission flagged as possibly restricted is still shared",
};

export const SIGNAL_STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  backtested: "Backtest passed",
  paper: "In paper trading",
  pending_approval: "Pending approval",
  approved: "Approved (7a alerts only)",
  rejected: "Rejected",
  retired: "Retired",
};

export const SLOT_LABEL: Record<string, string> = {
  s0830: "08:30",
  s1000: "10:00",
  s1130: "11:30",
  s1300: "13:00",
  s1430: "14:30",
  s1630: "16:30",
};
