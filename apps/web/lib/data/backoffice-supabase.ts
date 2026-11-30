// Back office over Supabase (DP 3.10-3.13, 3.15). Reads go through the row policies of migration 0015 (researcher+;
// invitations admin only); the only writes are its functions (error_review_tag, access_*, deployment_set_audience),
// which check the role and the rules themselves.
import type { SupabaseClient } from "@supabase/supabase-js";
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

import type { AuditRow, BackOfficeSource, ReviewRow } from "./backoffice-types.ts";
import { mapError } from "./supabase.ts";

interface Res {
  data: unknown;
  error: { code?: string; message: string } | null;
}
const rows = <T>(r: Res): T[] => {
  if (r.error) throw mapError(r.error);
  return (r.data ?? []) as T[];
};
const scalar = (r: Res): string => {
  if (r.error) throw mapError(r.error);
  return String(r.data);
};

type QueueRow = ErrorReviewItems & Partial<ErrorReviews> & { reviewed_at: string | null; n_reviews: number };

export function supabaseBackOffice(db: SupabaseClient): BackOfficeSource {
  return {
    async signalBoard() {
      const defs = rows<SignalDefinitions>(await db.from("signal_definitions").select("*").order("created_at", { ascending: false }).limit(20));
      return Promise.all(
        defs.map(async (definition) => {
          const id = definition.signal_definition_id;
          const backtest = rows<BacktestRuns>(await db.from("backtest_runs").select("*").eq("signal_definition_id", id).order("created_at", { ascending: false }).limit(1))[0] ?? null;
          const backtestDaily = backtest
            ? rows<SignalPerformance>(await db.from("signal_performance").select("*").eq("signal_definition_id", id).eq("mode", "backtest").eq("ref_id", backtest.backtest_run_id).order("session_date"))
            : [];
          const paperDaily = rows<SignalPerformance>(await db.from("signal_performance").select("*").eq("signal_definition_id", id).eq("mode", "paper").order("session_date"));
          const positions = rows<PaperPositions>(await db.from("paper_positions").select("*").eq("signal_definition_id", id).order("entry_session", { ascending: false }).limit(30));
          const recent = rows<Signals>(await db.from("signals").select("*").eq("signal_definition_id", id).order("generated_at", { ascending: false }).limit(30));
          return { definition, backtest, backtestDaily, paperDaily, positions, recent };
        }),
      );
    },
    async fvaBackOffice(target) {
      const report = rows<FvaReports>(await db.from("fva_reports").select("*").eq("target_id", target).order("as_of", { ascending: false }).limit(1))[0] ?? null;
      const drift = rows<DriftChecks>(await db.from("drift_checks").select("*").eq("target_id", target).order("as_of", { ascending: false }).limit(10));
      const q = rows<QueueRow>(await db.from("error_review_queue").select("*").eq("target_id", target).order("added_at", { ascending: false }).limit(100));
      const queue: ReviewRow[] = q.map((r) => ({
        item: { item_id: r.item_id, prediction_id: r.prediction_id, security_id: r.security_id, target_id: r.target_id, session_date: r.session_date, schedule_slot_id: r.schedule_slot_id,
          reason: r.reason, severity: Number(r.severity), detail: r.detail, queue_version: r.queue_version, added_at: r.added_at },
        latest: r.review_id ? { review_id: r.review_id, item_id: r.item_id, cause: r.cause!, follow_up: r.follow_up!, note: r.note ?? null, reviewer: r.reviewer!, at: r.reviewed_at! } : null,
        n_reviews: Number(r.n_reviews),
      }));
      return { target, report, drift, queue };
    },
    async tagReview(_viewer, itemId, cause, followUp, note) {
      return { review_id: scalar(await db.rpc("error_review_tag", { p_item_id: itemId, p_cause: cause, p_follow_up: followUp, p_note: note ?? null })) };
    },
    async auditTrail(limit = 200) {
      return rows<AuditRow>(await db.from("audit_trail").select("*").order("at", { ascending: false }).limit(limit));
    },
    async complianceRuns(limit = 20) {
      return rows<ComplianceRuns>(await db.from("compliance_runs").select("*").order("as_of", { ascending: false }).limit(limit));
    },
    async access() {
      const invitations = rows<AccessInvitations>(await db.from("access_invitations").select("*").order("created_at", { ascending: false }));
      const history = rows<AccessGrants>(await db.from("access_grants").select("*").order("seq", { ascending: false }).limit(500));
      const seen = new Set<string>();
      const current = history.filter((g) => (seen.has(g.user_id) ? false : (seen.add(g.user_id), true)));
      const deployments = rows<ModelDeployments>(await db.from("model_deployments").select("*").eq("state", "active"));
      const all = rows<AudienceAssessments>(
        await db.from("audience_assessments").select("*").in("model_version_id", deployments.map((d) => d.to_model_version_id)).order("created_at", { ascending: false }),
      );
      const done = new Set<string>();
      const assessments = all.filter((a) => (done.has(a.model_version_id) ? false : (done.add(a.model_version_id), true)));
      return { invitations, current, history, deployments, assessments };
    },
    async invite(_viewer, email, role, audience, note) {
      return { invitation_id: scalar(await db.rpc("access_invite", { p_email: email, p_role: role, p_audience: audience, p_note: note ?? null })) };
    },
    async changeAccess(_viewer, userId, role, audience, reason) {
      return { grant_id: scalar(await db.rpc("access_change", { p_user_id: userId, p_role: role, p_audience: audience, p_reason: reason })) };
    },
    async revokeAccess(_viewer, userId, reason) {
      return { grant_id: scalar(await db.rpc("access_revoke", { p_user_id: userId, p_reason: reason })) };
    },
    async setAudience(_viewer, deploymentId, audience, slices, note) {
      return {
        deployment_id: scalar(
          await db.rpc("deployment_set_audience", { p_deployment_id: deploymentId, p_audience: audience, p_slices: slices.length ? slices : null, p_note: note }),
        ),
      };
    },
  };
}
