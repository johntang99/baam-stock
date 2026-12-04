// Training back office fixture (SYNTHETIC, fictional): runs, datasets and a diff, model versions in every state, the
// DC §8.3 fictional evaluation (fails the gate) and a passing one, a live deployment and the review log. Actions
// follow the same rules as the database functions of migration 0013 (roles, gate, shadow minimum, four eyes).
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

import type { AdminSource, ModelAction, ModelActionInput, ShadowRow } from "./admin-types.ts";
import { DataError, ROLE_RANK } from "./types.ts";
import type { Viewer } from "./types.ts";

const SV = "contract-1.6" as const;

export interface AdminStore {
  runs: TrainingRuns[];
  metrics: TrainingRunMetrics[];
  datasets: TrainingDatasetVersions[];
  diffs: TrainingDatasetDiffs[];
  models: ModelVersions[];
  evaluations: ModelEvaluations[];
  deployments: ModelDeployments[];
  events: ModelReviewEvents[];
  shadowSessions: Record<string, number>;
  seq: number;
}

export const LIVE = "mdl_fx_regular_60m_market_logit_v3";
export const SHADOW_FAIL = "mdl_fx_regular_60m_market_event_logit_v1";
export const SHADOW_READY = "mdl_fx_regular_60m_market_event_logit_v2";
export const CANDIDATE = "mdl_fx_regular_60m_market_sector_company_v1";
export const PREVIOUS = "mdl_fx_regular_60m_market_logit_v2";
export const EVAL_FAIL = "eval_fx_ex83_event_v1_vs_live_v3";
export const EVAL_PASS = "eval_fx_event_v2_vs_live_v3";
export const EVAL_MOVE = "eval_fx_move_gbdt_v2_vs_v1"; // AC-28 P3: coverage in the band but 26.6 % wider than har_vol
export const DS_NEW = "ds_fx_regular_60m_20261206_v1";
export const DS_OLD = "ds_fx_regular_60m_20261129_v1";

function reliability(shift: number) {
  const pts = (cls: number) =>
    [0.15, 0.25, 0.35, 0.45, 0.55, 0.65].map((f, b) => ({ bin: b + 1, forecast: f, observed: Math.round(Math.max(0, Math.min(1, f + shift * (cls - 1) + (b % 2 ? 0.02 : -0.02))) * 100) / 100, n: 40 + 10 * b }));
  return { outperform: pts(2), flat: pts(1), underperform: pts(0) };
}

function evalMetrics(pass: boolean): Record<string, unknown> {
  const pair = (c: number, k: number, lo: number, hi: number) => ({ candidate: c, comparator: k, paired_diff: +(c - k).toFixed(4), ci95: [lo, hi] });
  return {
    hit_rate: pass ? pair(0.61, 0.58, 0.01, 0.05) : pair(0.58, 0.58, -0.06, 0.06),
    brier: pass ? pair(0.612, 0.648, -0.051, -0.021) : pair(0.641, 0.648, -0.019, 0.005),
    log_loss: pass ? pair(1.02, 1.07, -0.08, -0.02) : pair(1.07, 1.08, -0.03, 0.01),
    coverage: pass ? { candidate: 0.88, comparator: 0.9 } : { candidate: 0.5, comparator: 0.9 },
    brier_skill_score: pass
      ? { reference_model: "class_frequency", reference_brier: 0.666, candidate: 0.081, comparator: 0.027, paired_diff: 0.054, ci95: [0.03, 0.077] }
      : { reference_model: "class_frequency", reference_brier: 0.666, candidate: 0.038, comparator: 0.027, paired_diff: 0.011, ci95: [-0.008, 0.029] },
    calibration: { candidate: reliability(pass ? 0.01 : 0.06), comparator: reliability(0.03), max_gap: { candidate: pass ? 0.03 : 0.12, comparator: 0.08 } },
    confusion: {
      candidate: { outperform: { outperform: 21, flat: 8, underperform: 5 }, flat: { outperform: 7, flat: 19, underperform: 5 }, underperform: { outperform: 6, flat: 7, underperform: 22 } },
      comparator: { outperform: { outperform: 20, flat: 9, underperform: 5 }, flat: { outperform: 8, flat: 18, underperform: 5 }, underperform: { outperform: 6, flat: 8, underperform: 21 } },
    },
    groups: {
      "security:sec_nvda": { n: 52, brier_candidate: 0.62, brier_comparator: 0.65, brier_paired_diff: -0.03, hit_rate_candidate: 0.6, hit_rate_comparator: 0.57 },
      "security:sec_amd": { n: 48, brier_candidate: 0.66, brier_comparator: 0.646, brier_paired_diff: pass ? -0.004 : 0.014, hit_rate_candidate: 0.56, hit_rate_comparator: 0.59 },
      "slot:s1000": { n: 25, brier_candidate: 0.63, brier_comparator: 0.66, brier_paired_diff: -0.03, hit_rate_candidate: 0.6, hit_rate_comparator: 0.56 },
      "has_event:true": { n: 31, brier_candidate: 0.6, brier_comparator: 0.67, brier_paired_diff: -0.07, hit_rate_candidate: 0.64, hit_rate_comparator: 0.55 },
    },
    gate: { version: "gate-0.1", shadow_sessions_min: 20, holdout_sessions_min: 60, require_distinct_reviewer: true, holdout_days: pass ? 64 : 41, shadow_days: pass ? 22 : 9, degraded_groups: pass ? [] : [] },
  };
}

// regular_60m_move evaluation (SYNTHETIC): 80 % coverage within [77 %, 83 %], interval 26.6 % wider than har_vol (> 20 %)
function moveEval(): ModelEvaluations {
  const pair = (c: number, k: number, lo: number, hi: number) => ({ candidate: c, comparator: k, paired_diff: +(c - k).toFixed(4), ci95: [lo, hi] });
  return {
    schema_version: SV, evaluation_id: EVAL_MOVE, candidate_model_version_id: "mdl_fx_regular_60m_move_gbdt_v2", comparator_model_version_id: "mdl_fx_regular_60m_move_gbdt_v1",
    target_id: "regular_60m_move", eval_subset: "holdout+shadow", common_coverage: { n_eligible: 1400, n_candidate: 1390, n_comparator: 1392, n_common: 1386 },
    metrics: {
      pinball_loss: pair(0.231, 0.236, -0.011, 0.002),
      coverage: { candidate: 0.993, comparator: 0.994 },
      interval_coverage_p80: pair(0.812, 0.794, 0.004, 0.032),
      interval_coverage_p90: pair(0.905, 0.893, 0.002, 0.022),
      interval_width_p80: pair(1.62, 1.31, 0.27, 0.35),
      interval_width_p90: pair(2.05, 1.71, 0.3, 0.38),
      interval_width_vs_har: { har_p80_width: 1.28, over_pct: 26.6, too_wide: true },
      gate: { version: "gate-0.1", shadow_sessions_min: 20, holdout_days: 66, shadow_days: 21 },
    },
    n_independent_days: 87, n_event_clusters: 12, gate_config_version: "gate-0.1", gate_result: "fail", failed_conditions: ["pinball_ci_upper_not_below_0"],
    created_at: "2026-12-28T22:00:00.000Z",
  } as ModelEvaluations;
}

export function buildAdmin(): AdminStore {
  const t = (d: string) => `${d}T11:00:00.000Z`;
  const run = (id: string, ds: string, status: TrainingRuns["status"], started: string, err: TrainingRuns["error"] = null): TrainingRuns => ({
    schema_version: SV, training_run_id: id, dataset_version_id: ds, trigger: "manual", parent_model_version_id: null, code_version: "synthetic",
    config_hash: "0".repeat(64), random_seed: 20261128, status, stage: status === "completed" ? "done" : status, started_at: started,
    finished_at: status === "completed" || status === "failed" ? started.replace("11:00", "11:04") : null, error: err, artifact_paths: {}, idempotency_key: id,
  }) as TrainingRuns;
  const model = (id: string, rid: string, family: ModelVersions["model_family"], layers: ModelVersions["param_layers"], status: ModelVersions["status"], extra: Partial<ModelVersions> = {}): ModelVersions =>
    ({
      schema_version: SV, model_version_id: id, training_run_id: rid, target_id: "regular_60m", model_family: family, param_layers: layers,
      scope: { securities: layers === "market_sector_company" ? ["sec_nvda", "sec_amd", "sec_avgo", "sec_mu"] : [], sectors: ["semis"] },
      features: ["qqq_ret_30m", "smh_ret_15m", "rv_30m", ...(family === "market_event_logit" ? ["event_active", "event_log_minutes_since", "event_count_72h"] : [])],
      hyperparams: { C: 1.0, penalty: "l2" }, coefficients_path: `data/models/${rid}/model.json`, calibration_version: `cal_isotonic_${rid}`, artifact_sha256: "f".repeat(64),
      status,
      param_summary: {
        n_features: family === "market_event_logit" ? 23 : 20,
        classes: {
          outperform: [{ feature: "qqq_ret_30m", coef: 0.41 }, { feature: "smh_ret_15m", coef: 0.22 }, ...(family === "market_event_logit" ? [{ feature: "event_active", coef: 0.18 }] : [])],
          flat: [{ feature: "rv_30m", coef: -0.12 }],
          underperform: [{ feature: "qqq_ret_30m", coef: -0.39 }],
        },
        offsets: layers === "market_sector_company" ? { grp_sector_semiconductors: { outperform: 0.02, flat: 0.0, underperform: -0.02 }, grp_company_sec_amd: { outperform: 0.11, flat: -0.02, underperform: -0.09 } } : {},
      },
      ...extra,
    }) as ModelVersions;
  const m = (rid: string, seq: number, subset: TrainingRunMetrics["subset"], metric: TrainingRunMetrics["metric"], value: number, ref: TrainingRunMetrics["reference_model"] = null, ci: [number, number] | null = null): TrainingRunMetrics =>
    ({ schema_version: SV, training_run_id: rid, seq, stage: "evaluating", iteration: null, subset, target_id: "regular_60m", group_key: "all", metric, reference_model: ref,
       ci95_low: ci?.[0] ?? null, ci95_high: ci?.[1] ?? null, value, denominator: 4000, recorded_at: t("2026-12-06") }) as TrainingRunMetrics;
  const runs = [
    run("tr_fx_event_v2", DS_NEW, "completed", t("2026-12-06")),
    run("tr_fx_company_v1", DS_NEW, "completed", t("2026-12-06").replace("11:00", "10:00")),
    run("tr_fx_event_v1", DS_OLD, "completed", t("2026-11-29")),
    run("tr_fx_gbdt_v1", DS_NEW, "failed", t("2026-12-06").replace("11:00", "09:00"), { code: "ValueError", message: "the train split needs at least two label classes (synthetic)" }),
    run("tr_fx_live_v3", DS_OLD, "completed", t("2026-11-22")),
  ];
  const metrics: TrainingRunMetrics[] = [];
  let k = 0;
  for (const [subset, b, bss] of [["train", 0.6, 0.09], ["calibration", 0.63, 0.05], ["validation", 0.635, 0.047]] as const) {
    metrics.push(m("tr_fx_event_v2", k++, subset, "brier", b), m("tr_fx_event_v2", k++, subset, "hit_rate", 0.6), m("tr_fx_event_v2", k++, subset, "brier_skill_score", bss, "class_frequency", [bss - 0.02, bss + 0.02]));
  }
  const dsv = (id: string, end: string, rows: number, parent: string | null): TrainingDatasetVersions =>
    ({
      schema_version: SV, dataset_version_id: id, target_id: "regular_60m", feature_set_version: "fs-0.2", label_version: "lbl-0.1", source_versions: { synthetic: true },
      time_range: { start: "2021-01-04", end }, splits: [
        { name: "train", start: "2021-01-04", end: "2025-06-30", embargo_days: 1 }, { name: "calibration", start: "2025-07-02", end: "2025-12-31", embargo_days: 1 },
        { name: "validation", start: "2026-01-05", end: "2026-06-30", embargo_days: 1 }, { name: "holdout", start: "2026-07-02", end, embargo_days: 0 }],
      availability_check_passed: true, n_rows: rows, n_trading_days: 1488, n_event_clusters: 412, class_balance: { outperform: 0.34, flat: 0.31, underperform: 0.35 },
      exclusions: { no_sync_quote: 18210, news_time_unknown: 3304 }, parent_dataset_version_id: parent, manifest_path: `data/datasets/${id}/manifest.json`, created_at: t(end),
    }) as TrainingDatasetVersions;
  const models = [
    model(LIVE, "tr_fx_live_v3", "market_logit", "market", "live"),
    model(PREVIOUS, "tr_fx_live_v2", "market_logit", "market", "retired"),
    model(SHADOW_FAIL, "tr_fx_event_v1", "market_event_logit", "market", "shadow"),
    model(SHADOW_READY, "tr_fx_event_v2", "market_event_logit", "market", "shadow"),
    model(CANDIDATE, "tr_fx_company_v1", "market_event_logit", "market_sector_company", "candidate"),
  ];
  const ev = (id: string, cand: string, pass: boolean): ModelEvaluations =>
    ({
      schema_version: SV, evaluation_id: id, candidate_model_version_id: cand, comparator_model_version_id: LIVE, target_id: "regular_60m", eval_subset: "holdout+shadow",
      common_coverage: pass ? { n_eligible: 1400, n_candidate: 1232, n_comparator: 1260, n_common: 1220 } : { n_eligible: 200, n_candidate: 100, n_comparator: 180, n_common: 100 },
      metrics: evalMetrics(pass), n_independent_days: pass ? 86 : 41, n_event_clusters: pass ? 14 : 9, gate_config_version: "gate-0.1",
      gate_result: pass ? "pass" : "fail", failed_conditions: pass ? [] : ["coverage_drop_gt_10pp", "brier_ci_upper_not_below_0", "holdout_days_lt_60"],
      created_at: t("2026-12-28"),
    }) as ModelEvaluations;
  return {
    runs,
    metrics,
    datasets: [dsv(DS_NEW, "2026-12-04", 1184220, DS_OLD), dsv(DS_OLD, "2026-11-27", 1182348, null)],
    diffs: [
      {
        schema_version: SV, diff_id: "dsd_fx_0001", base_dataset_version_id: DS_OLD, dataset_version_id: DS_NEW,
        counts: { added: 1872, removed: 0, corrected: 3, filtered: 12, unfiltered: 1, unchanged: 1182332 },
        by_reason: { no_sync_start_quote: { base: 18200, new: 18209, newly_filtered: 9 }, news_time_unknown: { base: 3301, new: 3304, newly_filtered: 3 } },
        split_changes: { holdout: { from: "2026-07-02..2026-11-27", to: "2026-07-02..2026-12-04" } },
        samples: [
          { kind: "corrected", security_id: "sec_nvda", sample_ts: "2026-12-02T15:30:00Z", fields: ["relative_return_pp", "label"] },
          { kind: "filtered", security_id: "sec_amd", sample_ts: "2026-12-03T17:05:00Z", reason: "no_sync_start_quote" },
          { kind: "added", security_id: "sec_mu", sample_ts: "2026-12-04T14:35:00Z", exclusion: null },
        ],
        created_at: t("2026-12-06"),
      } as TrainingDatasetDiffs,
    ],
    models,
    evaluations: [ev(EVAL_FAIL, SHADOW_FAIL, false), ev(EVAL_PASS, SHADOW_READY, true), moveEval()],
    deployments: [
      { schema_version: SV, deployment_id: "dep_fx_0002", target_id: "regular_60m", scope: { securities: [], sectors: ["semis"] }, from_model_version_id: PREVIOUS,
        to_model_version_id: LIVE, approved_by: "fixture-reviewer-2", approval_note: "gate-0.1 passed (synthetic)", effective_at: "2026-11-24T14:30:00.000Z", audience: "internal",
        slices: null, state: "active", rollback_reason: null } as ModelDeployments,
      { schema_version: SV, deployment_id: "dep_fx_0001", target_id: "regular_60m", scope: { securities: [], sectors: ["semis"] }, from_model_version_id: null,
        to_model_version_id: PREVIOUS, approved_by: "fixture-reviewer-2", approval_note: "First go-live (synthetic)", effective_at: "2026-11-10T14:30:00.000Z", audience: "internal",
        slices: null, state: "superseded", rollback_reason: null } as ModelDeployments,
    ],
    events: [
      { schema_version: SV, review_event_id: "mre_fx_0003", model_version_id: SHADOW_READY, action: "enter_shadow", actor: "fixture-researcher", note: null, evaluation_id: null, deployment_id: null,
        from_status: "candidate", to_status: "shadow", at: "2026-11-27T15:00:00.000Z" } as ModelReviewEvents,
      { schema_version: SV, review_event_id: "mre_fx_0002", model_version_id: LIVE, action: "approve", actor: "fixture-reviewer-2", note: "gate-0.1 passed (synthetic)", evaluation_id: null,
        deployment_id: "dep_fx_0002", from_status: "pending_approval", to_status: "live", at: "2026-11-24T14:30:00.000Z" } as ModelReviewEvents,
    ],
    shadowSessions: { [SHADOW_FAIL]: 9, [SHADOW_READY]: 22 },
    seq: 10,
  };
}

function need(viewer: Viewer, role: "researcher" | "reviewer") {
  if (ROLE_RANK[viewer.role] < ROLE_RANK[role]) throw new DataError("forbidden", `${role} or above`);
}

export function fixtureAdmin(s: AdminStore): AdminSource {
  const byId = (id: string) => s.models.find((m) => m.model_version_id === id);
  const latest = (id: string) => s.evaluations.filter((e) => e.candidate_model_version_id === id).sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;
  const shadowRow = (m: ModelVersions): ShadowRow => ({ model: m, sessions: s.shadowSessions[m.model_version_id] ?? 0, needed: 20, latest: latest(m.model_version_id) });
  const log = (viewer: Viewer, model: string, action: ModelReviewEvents["action"], from: string, to: string, note: string | null, evaluation: string | null = null, dep: string | null = null) => {
    s.events.unshift({ schema_version: SV, review_event_id: `mre_fx_${++s.seq}`, model_version_id: model, action, actor: viewer.userId, note, evaluation_id: evaluation,
      deployment_id: dep, from_status: from, to_status: to, at: new Date().toISOString() } as ModelReviewEvents);
    const m = byId(model);
    if (m) m.status = to as ModelVersions["status"];
  };
  return {
    async trainingRuns(limit = 100) {
      return s.runs.slice(0, limit);
    },
    async trainingRun(id) {
      const run = s.runs.find((r) => r.training_run_id === id);
      return run ? { run, metrics: s.metrics.filter((x) => x.training_run_id === id), models: s.models.filter((x) => x.training_run_id === id) } : null;
    },
    async requestTraining(viewer, datasetVersionId, recipe) {
      need(viewer, "researcher");
      if (!s.datasets.some((d) => d.dataset_version_id === datasetVersionId)) throw new DataError("invalid", "unknown dataset version");
      return { job_id: `job_fx_train_${++s.seq}_${recipe}`, created: true };
    },
    async datasets() {
      return s.datasets;
    },
    async datasetCompare(id, baseId) {
      const dataset = s.datasets.find((d) => d.dataset_version_id === id);
      if (!dataset) return null;
      const bid = baseId ?? dataset.parent_dataset_version_id ?? null;
      const base = s.datasets.find((d) => d.dataset_version_id === bid) ?? null;
      const diff = s.diffs.find((d) => d.base_dataset_version_id === bid && d.dataset_version_id === id) ?? null;
      return { dataset, base, diff };
    },
    async modelVersions() {
      return s.models;
    },
    async evaluations(candidate) {
      return s.evaluations.filter((e) => !candidate || e.candidate_model_version_id === candidate);
    },
    async evaluation(id) {
      const evaluation = s.evaluations.find((e) => e.evaluation_id === id);
      return evaluation ? { evaluation, candidate: byId(evaluation.candidate_model_version_id) ?? null, comparator: byId(evaluation.comparator_model_version_id) ?? null } : null;
    },
    async shadowBoard() {
      return s.models.filter((m) => m.status === "shadow").map(shadowRow);
    },
    async approvals() {
      const pending = s.models
        .filter((m) => m.status === "pending_approval")
        .map((m) => {
          const submitted = s.events.find((e) => e.model_version_id === m.model_version_id && e.action === "submit") ?? null;
          return { model: m, submitted, evaluation: s.evaluations.find((e) => e.evaluation_id === submitted?.evaluation_id) ?? null };
        });
      return { pending, submittable: s.models.filter((m) => m.status === "shadow").map(shadowRow), deployments: s.deployments, events: s.events };
    },
    async modelAction(viewer: Viewer, action: ModelAction, id: string, input: ModelActionInput) {
      const note = (input.note ?? "").trim();
      if (action === "rollback") {
        need(viewer, "reviewer");
        if (!note) throw new DataError("invalid", "a reason is required");
        const d = s.deployments.find((x) => x.deployment_id === id && x.state === "active");
        if (!d) throw new DataError("invalid", "only the active deployment can be rolled back");
        d.state = "rolled_back";
        d.rollback_reason = note;
        log(viewer, d.to_model_version_id, "rollback", "live", "rolled_back", note, null, id);
        if (!d.from_model_version_id) return { result: null };
        const dep = `dep_fx_${++s.seq}`;
        s.deployments.unshift({ ...d, deployment_id: dep, from_model_version_id: d.to_model_version_id, to_model_version_id: d.from_model_version_id, approved_by: viewer.userId,
          approval_note: `rollback of ${id}: ${note}`, effective_at: new Date().toISOString(), state: "active", rollback_reason: null });
        log(viewer, d.from_model_version_id, "rollback", byId(d.from_model_version_id)?.status ?? "retired", "live", `restored by rollback of ${id}`, null, dep);
        return { result: dep };
      }
      const m = byId(id);
      if (!m) throw new DataError("invalid", "unknown model");
      if (action === "shadow") {
        need(viewer, "researcher");
        if (m.status !== "candidate") throw new DataError("invalid", `only a candidate can enter shadow (status ${m.status})`);
        log(viewer, id, "enter_shadow", m.status, "shadow", note || null);
        return { result: s.events[0].review_event_id };
      }
      if (action === "submit") {
        need(viewer, "researcher");
        if (m.status !== "shadow") throw new DataError("invalid", `only a model in shadow can be submitted (status ${m.status})`);
        const e = s.evaluations.find((x) => x.evaluation_id === input.evaluation_id);
        if (!e || e.candidate_model_version_id !== id) throw new DataError("invalid", "evaluation is not for this model");
        if (e.gate_result !== "pass") throw new DataError("invalid", `gate not passed: ${e.failed_conditions.join(", ")}`);
        const have = s.shadowSessions[id] ?? 0;
        if (have < 20) throw new DataError("invalid", `shadow_days_lt_20: ${have} settled shadow sessions`);
        log(viewer, id, "submit", "shadow", "pending_approval", note || null, e.evaluation_id);
        return { result: s.events[0].review_event_id };
      }
      need(viewer, "reviewer");
      if (!note) throw new DataError("invalid", action === "approve" ? "an approval note is required" : "a reason is required");
      if (action === "reject") {
        if (!["candidate", "shadow", "pending_approval"].includes(m.status)) throw new DataError("invalid", `model cannot be rejected (status ${m.status})`);
        log(viewer, id, "reject", m.status, "rejected", note);
        return { result: s.events[0].review_event_id };
      }
      if (m.status !== "pending_approval") throw new DataError("invalid", "model is not waiting for approval");
      const sub = s.events.find((e) => e.model_version_id === id && e.action === "submit");
      if (sub?.actor === viewer.userId) throw new DataError("forbidden", "the submitter cannot approve their own model");
      if (input.audience && input.audience !== "internal") // fixture models in approval have no audience assessment (DP 3.10)
        throw new DataError("invalid", `audience_not_assessed: assess ${id} before opening it to ${input.audience}`);
      const prev = s.deployments.find((d) => d.target_id === m.target_id && d.state === "active");
      const dep = `dep_fx_${++s.seq}`;
      if (prev) prev.state = "superseded";
      s.deployments.unshift({ schema_version: SV, deployment_id: dep, target_id: m.target_id, scope: m.scope ?? {}, from_model_version_id: prev?.to_model_version_id ?? null,
        to_model_version_id: id, approved_by: viewer.userId, approval_note: note, effective_at: new Date().toISOString(), audience: input.audience ?? "internal",
        slices: null, state: "active", rollback_reason: null } as ModelDeployments);
      if (prev) log(viewer, prev.to_model_version_id, "retire", "live", "retired", `superseded by ${dep}`, null, dep);
      log(viewer, id, "approve", "pending_approval", "live", note, sub?.evaluation_id ?? null, dep);
      return { result: dep };
    },
  };
}
