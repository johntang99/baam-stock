// Training back office view models (DP 3.01-3.07; DC §3.8, §6 /api/admin/*). Field names are the contract's.
import type {
  ModelDeployments,
  ModelEvaluations,
  ModelReviewEvents,
  ModelVersions,
  TrainingDatasetDiffs,
  TrainingDatasetVersions,
  TrainingRunMetrics,
  TrainingRuns,
} from "contracts";

import type { Viewer } from "./types.ts";

export interface TrainingRunDetail {
  run: TrainingRuns;
  metrics: TrainingRunMetrics[];
  models: ModelVersions[];
}

export interface DatasetCompare {
  dataset: TrainingDatasetVersions;
  base: TrainingDatasetVersions | null;
  diff: TrainingDatasetDiffs | null; // null: not computed yet (sr dataset-diff <base> <id>)
}

export interface EvaluationView {
  evaluation: ModelEvaluations;
  candidate: ModelVersions | null;
  comparator: ModelVersions | null;
}

export interface ShadowRow {
  model: ModelVersions;
  sessions: number; // settled shadow sessions (the same count the submit check uses)
  needed: number; // from the gate config the latest evaluation was judged with (gate-0.1: 20)
  latest: ModelEvaluations | null; // latest evaluation of this model
}

export interface PendingApproval {
  model: ModelVersions;
  submitted: ModelReviewEvents | null;
  evaluation: ModelEvaluations | null;
}

export interface ApprovalsView {
  pending: PendingApproval[];
  submittable: ShadowRow[]; // models in shadow (submit needs a passing evaluation)
  deployments: ModelDeployments[];
  events: ModelReviewEvents[];
}

export type ModelAction = "shadow" | "submit" | "approve" | "reject" | "rollback";

export interface ModelActionInput {
  evaluation_id?: string;
  note?: string;
  audience?: ModelDeployments["audience"];
  slices?: string[]; // approve at v2+: the passing slices to open (D-33)
}

export interface AdminSource {
  trainingRuns(limit?: number): Promise<TrainingRuns[]>;
  trainingRun(id: string): Promise<TrainingRunDetail | null>;
  requestTraining(viewer: Viewer, datasetVersionId: string, recipe: string): Promise<{ job_id: string; created: boolean }>;
  datasets(): Promise<TrainingDatasetVersions[]>;
  datasetCompare(id: string, baseId?: string): Promise<DatasetCompare | null>;
  modelVersions(): Promise<ModelVersions[]>;
  evaluations(candidate?: string): Promise<ModelEvaluations[]>;
  evaluation(id: string): Promise<EvaluationView | null>;
  shadowBoard(): Promise<ShadowRow[]>;
  approvals(): Promise<ApprovalsView>;
  modelAction(viewer: Viewer, action: ModelAction, id: string, input: ModelActionInput): Promise<{ result: string | null }>;
}

export const RECIPES = ["market_logit", "market_event_logit", "gbdt_direction", "market_sector", "market_sector_company"] as const;

export const MODEL_STATUS_LABEL: Record<string, string> = {
  candidate: "候选",
  shadow: "影子测试中",
  pending_approval: "待审批",
  live: "线上",
  retired: "已退役",
  rejected: "已拒绝",
  rolled_back: "已回滚",
};

export const LAYERS_LABEL: Record<string, string> = {
  market: "市场层",
  market_sector: "市场 + 行业",
  market_sector_company: "市场 + 行业 + 公司",
};

export const GATE_LABEL: Record<string, string> = { pass: "达标", fail: "未达标", inconclusive: "样本不足" };

// failed_conditions -> plain words (the name carries its threshold, e.g. coverage_drop_gt_10pp)
export function conditionText(c: string): string {
  const m = (re: RegExp) => c.match(re);
  let x: RegExpMatchArray | null;
  if ((x = m(/^holdout_days_lt_(\d+)$/))) return `留出期独立交易日少于 ${x[1]} 天`;
  if ((x = m(/^shadow_days_lt_(\d+)$/))) return `影子测试已结算交易日少于 ${x[1]} 天`;
  if ((x = m(/^coverage_drop_gt_(\d+)pp$/))) return `覆盖率比对照下降超过 ${x[1]} 个百分点`;
  if (c.startsWith("brier_ci_upper_not_below")) return "Brier 配对差 95% 区间上界不低于 0（改善不显著）";
  if (c.startsWith("pinball_ci_upper_not_below")) return "pinball 配对差 95% 区间上界不低于 0（改善不显著）";
  if (c.startsWith("key_group_degradation")) return "有关键分组的 Brier 退化超过 0.005";
  if (c === "p80_coverage_outside_band") return "80% 区间实测覆盖率不在 [77%, 83%] 内";
  if (c === "company_offset_holdout_not_improved") return "公司参数在留出期没有显著改善";
  if (c === "company_offset_shadow_not_improved") return "公司参数在影子期没有显著改善";
  if ((x = m(/^n_common_lt_(\d+)$/))) return `共同样本少于 ${x[1]} 条，无法下结论`;
  return c;
}
