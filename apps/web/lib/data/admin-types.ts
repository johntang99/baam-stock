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
  candidate: "Candidate",
  shadow: "In shadow test",
  pending_approval: "Pending approval",
  live: "Live",
  retired: "Retired",
  rejected: "Rejected",
  rolled_back: "Rolled back",
};

export const LAYERS_LABEL: Record<string, string> = {
  market: "Market only",
  market_sector: "Market + sector",
  market_sector_company: "Market + sector + company",
};

export const GATE_LABEL: Record<string, string> = { pass: "Pass", fail: "Fail", inconclusive: "Insufficient sample" };

// failed_conditions -> plain words (the name carries its threshold, e.g. coverage_drop_gt_10pp)
export function conditionText(c: string): string {
  const m = (re: RegExp) => c.match(re);
  let x: RegExpMatchArray | null;
  if ((x = m(/^holdout_days_lt_(\d+)$/))) return `Fewer than ${x[1]} independent trading days in holdout`;
  if ((x = m(/^shadow_days_lt_(\d+)$/))) return `Fewer than ${x[1]} settled trading days in shadow test`;
  if ((x = m(/^coverage_drop_gt_(\d+)pp$/))) return `Coverage dropped more than ${x[1]}pp vs comparator`;
  if (c.startsWith("brier_ci_upper_not_below")) return "Upper bound of 95% CI for paired Brier difference is not below 0 (improvement not significant)";
  if (c.startsWith("pinball_ci_upper_not_below")) return "Upper bound of 95% CI for paired pinball difference is not below 0 (improvement not significant)";
  if (c.startsWith("key_group_degradation")) return "Brier degraded by more than 0.005 in a key group";
  if (c === "p80_coverage_outside_band") return "Observed coverage of the 80% interval is outside [77%, 83%]";
  if (c === "company_offset_holdout_not_improved") return "Company parameters did not improve significantly in holdout";
  if (c === "company_offset_shadow_not_improved") return "Company parameters did not improve significantly in shadow";
  if ((x = m(/^n_common_lt_(\d+)$/))) return `Fewer than ${x[1]} common samples; no conclusion possible`;
  return c;
}
