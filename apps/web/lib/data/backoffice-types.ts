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
  internal: "仅研发（未开放）",
  selected_v1: "层级 v1 · 证据 + 预期波动",
  selected_v2: "层级 v2 · 方向概率（达标切片）",
  selected_v3: "层级 v3 · 其他目标",
};

export const TARGET_LEVEL: Record<string, Audience> = {
  regular_60m_move: "selected_v1",
  regular_60m: "selected_v2",
  regular_to_close: "selected_v3",
  next_regular_session: "selected_v3",
};

export const CAUSE_LABEL: Record<ErrorCause, string> = {
  news_missed: "新闻漏抓",
  time_misaligned: "时间错位",
  benchmark_issue: "基准问题",
  data_delay: "数据延迟",
  wrong_attribution: "事件归因错误",
  regime_shift: "行情状态变化",
  true_surprise: "真正意外",
  other: "其他（需说明）",
};

export const FOLLOW_UP_LABEL: Record<FollowUp, string> = {
  none: "无",
  data_fix: "数据修复",
  extraction_fix: "提取修复",
  event_taxonomy: "补充事件分类",
  llm_eval_sample: "加入 LLM 评估集",
  feature_candidate: "特征候选",
  calibration_review: "校准复查",
};

export const CHECK_LABEL: Record<string, string> = {
  restricted_cited_in_viewer_content: "日常页面可读的分析引用了非公开证据",
  public_evidence_not_display_licensed: "公开证据的来源授权不允许展示",
  restricted_in_features: "预测用到了只有受限证据的事件",
  restricted_submission_visible: "被判为疑似受限的用户补充仍在共享",
};

export const SIGNAL_STATUS_LABEL: Record<string, string> = {
  draft: "草稿",
  backtested: "回测达标",
  paper: "模拟盘中",
  pending_approval: "待审批",
  approved: "已批准（仅可用于 7a 提醒）",
  rejected: "已拒绝",
  retired: "已退役",
};

export const SLOT_LABEL: Record<string, string> = {
  s0830: "08:30",
  s1000: "10:00",
  s1130: "11:30",
  s1300: "13:00",
  s1430: "14:30",
  s1630: "16:30",
};
