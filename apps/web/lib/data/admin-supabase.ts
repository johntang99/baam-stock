// Training back office over Supabase (DP 3.01-3.07). Reads go through the researcher+ row policies of migration
// 0013; the only writes are its lifecycle functions (shadow / submit / approve / reject / rollback) and the training
// request, which check the role and the gate themselves.
import type { SupabaseClient } from "@supabase/supabase-js";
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
import { mapError } from "./supabase.ts";
import { DataError } from "./types.ts";
import type { Viewer } from "./types.ts";

interface Res {
  data: unknown;
  error: { code?: string; message: string } | null;
}
const rows = <T>(r: Res): T[] => {
  if (r.error) throw mapError(r.error);
  return (r.data ?? []) as T[];
};
const one = <T>(r: Res): T | null => rows<T>(r)[0] ?? null;

export function supabaseAdmin(db: SupabaseClient): AdminSource {
  async function sessions(model: string): Promise<number> {
    const r = await db.rpc("shadow_session_count", { p_model: model });
    if (r.error) throw mapError(r.error);
    return Number(r.data ?? 0);
  }
  async function latestEval(model: string): Promise<ModelEvaluations | null> {
    return one<ModelEvaluations>(
      await db.from("model_evaluations").select("*").eq("candidate_model_version_id", model).order("created_at", { ascending: false }).limit(1),
    );
  }
  async function shadowRows(models: ModelVersions[]): Promise<ShadowRow[]> {
    return Promise.all(
      models.map(async (m) => {
        const latest = await latestEval(m.model_version_id);
        const gate = (latest?.metrics as { gate?: { shadow_sessions_min?: number } } | undefined)?.gate;
        return { model: m, sessions: await sessions(m.model_version_id), needed: gate?.shadow_sessions_min ?? 20, latest };
      }),
    );
  }
  return {
    async trainingRuns(limit = 100) {
      return rows<TrainingRuns>(await db.from("training_runs").select("*").order("started_at", { ascending: false }).limit(limit));
    },
    async trainingRun(id) {
      const run = one<TrainingRuns>(await db.from("training_runs").select("*").eq("training_run_id", id));
      if (!run) return null;
      const metrics = rows<TrainingRunMetrics>(await db.from("training_run_metrics").select("*").eq("training_run_id", id).order("seq"));
      const models = rows<ModelVersions>(await db.from("model_versions").select("*").eq("training_run_id", id));
      return { run, metrics, models };
    },
    async requestTraining(_viewer: Viewer, datasetVersionId: string, recipe: string) {
      const x = one<{ job_id: string; created: boolean }>(
        await db.rpc("request_training_run", { p_dataset_version_id: datasetVersionId, p_recipe: recipe }),
      );
      if (!x) throw new DataError("failure", "no job returned");
      return x;
    },
    async datasets() {
      return rows<TrainingDatasetVersions>(await db.from("training_dataset_versions").select("*").order("created_at", { ascending: false }).limit(200));
    },
    async datasetCompare(id, baseId) {
      const dataset = one<TrainingDatasetVersions>(await db.from("training_dataset_versions").select("*").eq("dataset_version_id", id));
      if (!dataset) return null;
      const bid = baseId ?? dataset.parent_dataset_version_id ?? null;
      const base = bid ? one<TrainingDatasetVersions>(await db.from("training_dataset_versions").select("*").eq("dataset_version_id", bid)) : null;
      const diff = base
        ? one<TrainingDatasetDiffs>(
            await db.from("training_dataset_diffs").select("*").eq("base_dataset_version_id", base.dataset_version_id).eq("dataset_version_id", id),
          )
        : null;
      return { dataset, base, diff };
    },
    async modelVersions() {
      return rows<ModelVersions>(await db.from("model_versions").select("*").order("model_version_id", { ascending: false }).limit(300));
    },
    async evaluations(candidate) {
      let q = db.from("model_evaluations").select("*").order("created_at", { ascending: false }).limit(200);
      if (candidate) q = q.eq("candidate_model_version_id", candidate);
      return rows<ModelEvaluations>(await q);
    },
    async evaluation(id) {
      const evaluation = one<ModelEvaluations>(await db.from("model_evaluations").select("*").eq("evaluation_id", id));
      if (!evaluation) return null;
      const ms = rows<ModelVersions>(
        await db.from("model_versions").select("*").in("model_version_id", [evaluation.candidate_model_version_id, evaluation.comparator_model_version_id]),
      );
      const by = (x: string) => ms.find((m) => m.model_version_id === x) ?? null;
      return { evaluation, candidate: by(evaluation.candidate_model_version_id), comparator: by(evaluation.comparator_model_version_id) };
    },
    async shadowBoard() {
      return shadowRows(rows<ModelVersions>(await db.from("model_versions").select("*").eq("status", "shadow")));
    },
    async approvals() {
      const pendingModels = rows<ModelVersions>(await db.from("model_versions").select("*").eq("status", "pending_approval"));
      const pending = await Promise.all(
        pendingModels.map(async (m) => {
          const submitted = one<ModelReviewEvents>(
            await db.from("model_review_events").select("*").eq("model_version_id", m.model_version_id).eq("action", "submit").order("at", { ascending: false }).limit(1),
          );
          const evaluation = submitted?.evaluation_id
            ? one<ModelEvaluations>(await db.from("model_evaluations").select("*").eq("evaluation_id", submitted.evaluation_id))
            : null;
          return { model: m, submitted, evaluation };
        }),
      );
      const submittable = await shadowRows(rows<ModelVersions>(await db.from("model_versions").select("*").eq("status", "shadow")));
      const deployments = rows<ModelDeployments>(await db.from("model_deployments").select("*").order("effective_at", { ascending: false }).limit(100));
      const events = rows<ModelReviewEvents>(await db.from("model_review_events").select("*").order("at", { ascending: false }).limit(100));
      return { pending, submittable, deployments, events };
    },
    async modelAction(_viewer: Viewer, action: ModelAction, id: string, input: ModelActionInput) {
      const call = {
        shadow: () => db.rpc("model_enter_shadow", { p_model_version_id: id, p_note: input.note ?? null }),
        submit: () => db.rpc("model_submit_for_approval", { p_model_version_id: id, p_evaluation_id: input.evaluation_id ?? "", p_note: input.note ?? null }),
        approve: () => db.rpc("model_approve", { p_model_version_id: id, p_note: input.note ?? "", p_audience: input.audience ?? "internal", p_slices: input.slices?.length ? input.slices : null }),
        reject: () => db.rpc("model_reject", { p_model_version_id: id, p_note: input.note ?? "" }),
        rollback: () => db.rpc("deployment_rollback", { p_deployment_id: id, p_reason: input.note ?? "" }),
      }[action];
      const r = await call();
      if (r.error) throw mapError(r.error);
      return { result: r.data == null ? null : String(r.data) };
    },
  };
}
