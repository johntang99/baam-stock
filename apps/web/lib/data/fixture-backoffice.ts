// Back office fixture (SYNTHETIC, fictional; DP 3.10-3.13, 3.15). Mirrors AC-55: over the last 20 sessions the 10:00
// slot's forecasts are too confident — the report flags slot s1000 (calibration gap, residual CI above 0), the drift
// check fires with s1000 flagged and a recalibration candidate waits in shadow (never live). Access: invitation-only
// accounts with visibility levels; actions follow the rules of migration 0015 (roles, passing slices, own access).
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
} from "contracts";

import type { Audience, AuditRow, BackOfficeSource, ErrorCause, FollowUp, FvaTarget, GroupRow, SignalBoardRow } from "./backoffice-types.ts";
import { TARGET_LEVEL } from "./backoffice-types.ts";
import type { AdminStore } from "./fixture-admin.ts";
import { LIVE, SHADOW_READY } from "./fixture-admin.ts";
import { DataError, ROLE_RANK } from "./types.ts";
import type { Viewer } from "./types.ts";

const SV = "contract-1.6" as const;
const AS_OF = "2026-12-09T23:00:00.000Z";
export const RECAL = "mdl_fx_regular_60m_recal_v1";
export const SLICE_OK = ["sec_nvda|midday|no_news", "sec_nvda|late|no_news"];

export interface BackOfficeStore {
  reports: FvaReports[];
  drift: DriftChecks[];
  items: ErrorReviewItems[];
  reviews: ErrorReviews[];
  compliance: ComplianceRuns[];
  audit: AuditRow[];
  invitations: AccessInvitations[];
  grants: AccessGrants[];
  assessments: AudienceAssessments[];
  signals: SignalBoardRow[];
  seq: number;
}

// Phase 6 board (SYNTHETIC, fictional): one example definition in paper trading, its passing walk-forward backtest and 25
// paper sessions. Deterministic pseudo-random daily returns (no Math.random: stable screenshots).
function signalBoard(): SignalBoardRow[] {
  const SVd = "contract-1.6" as const;
  const id = "sigdef_fx_close5d_example_v1";
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5);
  const series = (mode: "backtest" | "paper", ref: string, n: number, from: Date, drift: number): SignalPerformance[] => {
    let eq = 1;
    let peak = 1;
    const out: SignalPerformance[] = [];
    const d = new Date(from);
    while (out.length < n) {
      d.setUTCDate(d.getUTCDate() + 1);
      if (d.getUTCDay() === 0 || d.getUTCDay() === 6) continue;
      const r = drift + rnd() * 0.0006;
      eq *= 1 + r;
      peak = Math.max(peak, eq);
      out.push({ schema_version: SVd, signal_definition_id: id, mode, session_date: d.toISOString().slice(0, 10), ref_id: ref, daily_net_return: +r.toFixed(8),
        equity: +eq.toFixed(8), drawdown: +Math.min(0, eq / peak - 1).toFixed(8), n_open: 3, turnover: 0.012, deviation: null, computed_at: "2026-12-29T22:30:00.000Z" });
    }
    return out;
  };
  const bt = "bt_fx_close5d_example";
  const backtestDaily = series("backtest", bt, 252, new Date("2024-11-29T00:00:00Z"), 0.00006);
  const paperDaily = series("paper", "paper", 25, new Date("2026-11-30T00:00:00Z"), 0.00005);
  paperDaily[paperDaily.length - 1].deviation = { ok: true, paper_sessions: 25, paper_mean_daily: 0.00005, band: [0.00001, 0.00011], cost_gap_bp: 0.4 };
  const definition: SignalDefinitions = {
    schema_version: SVd, signal_definition_id: id, name: "close5d_relative_example", version: 1, status: "paper", created_by: "fixture-researcher",
    created_at: "2026-11-30T15:00:00.000Z", supersedes_definition_id: null, input_targets: ["close_5d"], input_model_version_ids: ["mdl_fx_close_5d_v1"],
    cost_model_version: "cost-0.1", gate_config_version: "signal-0.1",
    rules: { entry: { target: "close_5d", min_prob: 0.5, min_edge: 0.15, data_quality: ["ok"], max_event_count_5d: 2 }, direction: { sides: ["long", "short"], hedge: "basket" },
      sizing: { max_weight_pct: 2.0, target_risk_pp: 1.0, scale: "inverse_sigma" }, exit: { stop_sigma: 1.5, take_sigma: 2.0, max_hold_sessions: 5 },
      invalidation: { on_new_event: true, data_quality_block: ["stale", "partial", "failed"], on_model_not_live: true, on_drift_alert: true } },
  };
  const backtest: BacktestRuns = {
    schema_version: SVd, backtest_run_id: bt, signal_definition_id: id, cost_model_version: "cost-0.1", config_hash: "0".repeat(64), code_version: "fixture",
    data_range: { start: "2016-01-04", end: "2026-11-27", securities: ["sec_nvda", "sec_amd", "sec_avgo", "sec_mu"] },
    folds: Array.from({ length: 32 }, (_, i) => ({ fold: i, model_ref: `wf${i}` })), status: "completed", gate_config_version: "signal-0.1", gate_result: "pass", failed_conditions: [],
    metrics: { oos_sessions: 1984, n_trades: 1183, hit_rate: 0.58, mean_daily_return: 0.00006, mean_daily_return_ci95: [0.00004, 0.00008], sharpe: 1.9, max_drawdown_pct: 1.2,
      avg_daily_turnover: 0.013, max_adv_participation: 0.000002, mean_cost_pp: 0.17, avg_hold_sessions: 4.9, gate: { version: "signal-0.1", paper_sessions_min: 63 } },
    created_at: "2026-11-30T16:00:00.000Z", idempotency_key: "fx",
  };
  const pos = (sec: string, dir: "long" | "short", entry: string, exit: string | null, reason: string | null, net: number | null): PaperPositions => ({
    schema_version: SVd, paper_position_id: `pp_fx_${sec}_${entry}`, signal_definition_id: id, signal_id: `sig_fx_${sec}_${entry}`, security_id: sec, direction: dir,
    weight: 0.6, entry_session: entry, entry_price: 100, hedged: true, status: exit ? "closed" : "open", exit_session: exit, exit_price: exit ? 101 : null,
    exit_reason: reason, net_ret_pp: net,
  });
  const positions = [pos("sec_nvda", "long", "2026-12-28", null, null, null), pos("sec_mu", "short", "2026-12-24", null, null, null),
    pos("sec_amd", "long", "2026-12-17", "2026-12-24", "max_hold", 0.84), pos("sec_avgo", "short", "2026-12-15", "2026-12-18", "stop", -4.71)];
  const sig = (sec: string, action: "enter" | "no_entry", reasons: Record<string, unknown>): Signals => ({
    schema_version: SVd, signal_id: `sig_fx_${sec}_20261228`, signal_definition_id: id, security_id: sec, session_date: "2026-12-28", generated_at: "2026-12-28T22:30:00.000Z",
    action, direction: action === "enter" ? "long" : null, size_pct: action === "enter" ? 0.6 : null, stop_rel_pp: action === "enter" ? -4.6 : null,
    take_rel_pp: action === "enter" ? 6.1 : null, max_hold_sessions: action === "enter" ? 5 : null, prediction_ids: [`pred_fx_${sec}_20261228_close_5d`], reasons,
    state: action === "enter" ? "filled" : "expired", idempotency_key: `fx|${sec}`,
  });
  const recent = [sig("sec_nvda", "enter", { edge: 0.21, p_outperform: 0.55 }), sig("sec_amd", "no_entry", { blocked: [], edge: 0.04 }),
    sig("sec_avgo", "no_entry", { blocked: ["new_event"] }), sig("sec_mu", "no_entry", { blocked: ["position_open"] })];
  return [{ definition, backtest, backtestDaily, paperDaily, positions, recent }];
}

function g(key: string, n: number, o: Partial<GroupRow> = {}): GroupRow {
  const enough = n >= 30;
  return {
    key,
    n_settled: n,
    n_sessions: Math.min(60, Math.round(n / 4)),
    enough,
    hit_rate: enough ? 0.47 : null,
    brier: enough ? 0.632 : null,
    bss_class_frequency: enough ? 0.021 : null,
    coverage_p80: enough ? 0.79 : null,
    coverage_p90: enough ? 0.89 : null,
    mean_width_pp: enough ? 1.18 : null,
    residual: enough ? 0.004 : null,
    residual_ci95: enough ? [-0.031, 0.04] : null,
    residual_kind: "confidence_minus_accuracy",
    calibration_gap: enough ? 0.03 : null,
    flags: [],
    ...o,
  };
}

const bins = (pts: [number, number, number][]) =>
  pts.map(([lo, mf, ob], i) => ({ p_low: lo, p_high: +(lo + 0.1).toFixed(1), n: [38, 92, 70, 40][i] ?? 20, mean_forecast: mf, observed: ob }));

function direction(): FvaReports {
  const s1000: GroupRow = g("s1000", 240, { hit_rate: 0.41, brier: 0.741, bss_class_frequency: -0.112, residual: 0.168, residual_ci95: [0.071, 0.262], calibration_gap: 0.172, flags: ["calibration_gap", "residual_bias"] });
  const groups = {
    all: [g("all", 1200, { hit_rate: 0.46, brier: 0.655 })],
    slot: [g("s0830", 240), s1000, g("s1130", 240, { residual: -0.012 }), g("s1300", 240, { residual: 0.01 }), g("s1430", 240, { residual: -0.006 })],
    security: [g("sec_amd", 300), g("sec_avgo", 300), g("sec_mu", 300), g("sec_nvda", 300, { residual: 0.051, residual_ci95: [-0.004, 0.105] })],
    regime: [g("high_vol", 400, { brier: 0.668 }), g("low_vol", 400, { brier: 0.61 }), g("normal_vol", 400)],
  };
  return {
    schema_version: SV,
    report_id: "fvr_fx_regular_60m_20261209",
    target_id: "regular_60m",
    as_of: AS_OF,
    config_version: "fvr-0.1",
    window_sessions: 60,
    model_version_ids: [LIVE],
    groups,
    calibration_by_slot: [
      { slot: "s0830", n: 240, gap: 0.028, enough: true, bins: bins([[0.3, 0.36, 0.34], [0.4, 0.45, 0.44], [0.5, 0.54, 0.52], [0.6, 0.64, 0.6]]) },
      { slot: "s1000", n: 240, gap: 0.172, enough: true, bins: bins([[0.3, 0.37, 0.35], [0.4, 0.45, 0.42], [0.5, 0.55, 0.43], [0.7, 0.78, 0.31]]) },
      { slot: "s1130", n: 240, gap: 0.024, enough: true, bins: bins([[0.3, 0.36, 0.37], [0.4, 0.45, 0.46], [0.5, 0.54, 0.53], [0.6, 0.63, 0.61]]) },
      { slot: "s1300", n: 240, gap: 0.031, enough: true, bins: bins([[0.3, 0.35, 0.33], [0.4, 0.44, 0.45], [0.5, 0.55, 0.52], [0.6, 0.65, 0.62]]) },
      { slot: "s1430", n: 240, gap: 0.026, enough: true, bins: bins([[0.3, 0.36, 0.38], [0.4, 0.45, 0.43], [0.5, 0.54, 0.55], [0.6, 0.64, 0.62]]) },
    ] as unknown as FvaReports["calibration_by_slot"],
    flags: [
      { dim: "slot", key: "s1000", kind: "calibration_gap", residual: 0.168, residual_ci95: [0.071, 0.262], calibration_gap: 0.172, n: 240 },
      { dim: "slot", key: "s1000", kind: "residual_bias", residual: 0.168, residual_ci95: [0.071, 0.262], calibration_gap: 0.172, n: 240 },
    ] as unknown as FvaReports["flags"],
    created_at: AS_OF,
  };
}

function move(): FvaReports {
  const m = (key: string, n: number, o: Partial<GroupRow> = {}) =>
    g(key, n, { residual_kind: "abs_move_minus_p50_pp", hit_rate: null, brier: null, bss_class_frequency: null, calibration_gap: null, residual: 0.02, residual_ci95: [-0.03, 0.07], ...o });
  return {
    schema_version: SV,
    report_id: "fvr_fx_regular_60m_move_20261209",
    target_id: "regular_60m_move",
    as_of: AS_OF,
    config_version: "fvr-0.1",
    window_sessions: 60,
    model_version_ids: ["mdl_fx_regular_60m_move_gbdt_v1"],
    groups: { all: [m("all", 1200)], slot: [m("s0830", 240), m("s1000", 240), m("s1130", 240), m("s1300", 240), m("s1430", 240)], security: [m("sec_nvda", 300), m("sec_amd", 300), m("sec_avgo", 300), m("sec_mu", 300)], regime: [m("low_vol", 400), m("normal_vol", 400), m("high_vol", 400, { coverage_p80: 0.74 })] },
    calibration_by_slot: [],
    flags: [],
    created_at: AS_OF,
  };
}

function drift(): DriftChecks[] {
  const grp = (dim: string, key: string, diff: number, lo: number, hi: number) => ({ dim, key, result: lo > 0 ? "drift" : "ok", diff, ci95: [lo, hi], flagged: lo > 0, recent: { n: 80, n_sessions: 20, value: 0.64 + diff } });
  return [
    {
      schema_version: SV, drift_check_id: "dft_fx_regular_60m_20261209", target_id: "regular_60m", model_version_id: LIVE, as_of: AS_OF, config_version: "drift-0.1", metric: "brier",
      recent: { from: "2026-11-10", to: "2026-12-09", n_sessions: 20, n: 400, value: 0.688 }, reference: { source: "live", from: "2026-08-13", to: "2026-11-09", n_sessions: 60, n: 1200, value: 0.641 },
      diff: 0.047, ci95: [0.018, 0.077], result: "drift",
      by_group: [grp("slot", "s0830", 0.004, -0.04, 0.05), grp("slot", "s1000", 0.212, 0.124, 0.301), grp("slot", "s1130", 0.006, -0.038, 0.049), grp("slot", "s1300", -0.01, -0.052, 0.033), grp("slot", "s1430", 0.002, -0.041, 0.046)],
      alert_id: "alert_fx_drift_regular_60m", recalibration_model_version_id: RECAL, created_at: AS_OF,
    },
    {
      schema_version: SV, drift_check_id: "dft_fx_regular_60m_move_20261209", target_id: "regular_60m_move", model_version_id: "mdl_fx_regular_60m_move_gbdt_v1", as_of: AS_OF, config_version: "drift-0.1",
      metric: "coverage_p80", recent: { from: "2026-11-10", to: "2026-12-09", n_sessions: 20, n: 400, value: 0.79 }, reference: { source: "nominal", value: 0.8, tolerance: 0.1 },
      diff: -0.01, ci95: [-0.05, 0.03], result: "ok", by_group: [], alert_id: null, recalibration_model_version_id: null, created_at: AS_OF,
    },
  ];
}

function items(): ErrorReviewItems[] {
  const it = (n: number, sec: string, day: string, top: number, outcome: string): ErrorReviewItems => ({
    schema_version: SV, item_id: `erq_fx_${n}`, prediction_id: `pred_fx_review_${n}`, security_id: sec, target_id: "regular_60m", session_date: day, schedule_slot_id: "s1000",
    reason: "confident_miss", severity: top, queue_version: "erq-0.1", added_at: `${day}T22:30:00.000Z`,
    detail: { flags: { confident_miss: top }, predicted_class: "outperform", outcome_class: outcome, probabilities: { outperform: top, flat: +((1 - top) / 2).toFixed(2), underperform: +((1 - top) / 2).toFixed(2) },
      relative_return_pp: outcome === "underperform" ? -0.74 : 0.02, interval: { p10: -0.9, p50: 0.1, p90: 1.1 }, snapshot_id: `snap_fx_review_${n}`, explanation_summary: "Fell on heavy volume in the first 30 minutes; no confirmed cause found before the move (synthetic)", published_at: `${day}T15:00:00.000Z` },
  });
  return [it(1, "sec_nvda", "2026-12-09", 0.81, "underperform"), it(2, "sec_amd", "2026-12-09", 0.78, "flat"), it(3, "sec_mu", "2026-12-08", 0.76, "underperform"),
    { ...it(4, "sec_avgo", "2026-12-08", 0.72, "flat"), reason: "outside_p80", severity: 0.42, detail: { ...it(4, "sec_avgo", "2026-12-08", 0.72, "flat").detail, flags: { outside_p80: 0.42, confident_miss: 0.72 } } }];
}

export function buildBackOffice(): BackOfficeStore {
  return {
    reports: [direction(), move()],
    drift: drift(),
    items: items(),
    reviews: [{ schema_version: SV, review_id: "erv_fx_1", item_id: "erq_fx_3", cause: "regime_shift", follow_up: "calibration_review", note: "Opening volatility widened (synthetic)", reviewer: "fixture-researcher", at: "2026-12-09T14:00:00.000Z" }],
    compliance: [
      { schema_version: SV, compliance_run_id: "cpl_fx_20261209", as_of: AS_OF, config_version: "compliance-0.1", status: "pass", alert_id: null, created_at: AS_OF,
        checks: [{ check: "restricted_cited_in_viewer_content", severity: "critical", n_checked: 182, n_findings: 0 }, { check: "public_evidence_not_display_licensed", severity: "warning", n_checked: 640, n_findings: 0 }, { check: "restricted_in_features", severity: "critical", n_checked: 960, n_findings: 0 }, { check: "restricted_submission_visible", severity: "critical", n_checked: 12, n_findings: 0 }],
        findings: [] },
      { schema_version: SV, compliance_run_id: "cpl_fx_20261208", as_of: "2026-12-08T23:00:00.000Z", config_version: "compliance-0.1", status: "findings", alert_id: "alert_fx_compliance", created_at: "2026-12-08T23:00:00.000Z",
        checks: [{ check: "restricted_cited_in_viewer_content", severity: "critical", n_checked: 176, n_findings: 0 }, { check: "public_evidence_not_display_licensed", severity: "warning", n_checked: 631, n_findings: 1 }, { check: "restricted_in_features", severity: "critical", n_checked: 948, n_findings: 0 }, { check: "restricted_submission_visible", severity: "critical", n_checked: 12, n_findings: 0 }],
        findings: [{ check: "public_evidence_not_display_licensed", severity: "warning", object_type: "source_document_version", object_id: "dv_fx_news_17", detail: { source_id: "src_fx_newswire", license_scope: "licensed_internal" } }] },
    ],
    audit: [
      { source: "audit_log", id: "alog_fx_3", actor: "system:compliance", action: "compliance_run", object_type: "compliance_run", object_id: "cpl_fx_20261209", at: AS_OF, detail: { status: "pass", n_findings: 0 } },
      { source: "audit_log", id: "alog_fx_2", actor: "fixture-researcher", action: "error_review_tagged", object_type: "error_review_item", object_id: "erq_fx_3", at: "2026-12-09T14:00:00.000Z", detail: { cause: "regime_shift" } },
      { source: "model_review_events", id: "mre_fx_0002", actor: "fixture-reviewer-2", action: "approve", object_type: "model_version", object_id: LIVE, at: "2026-11-24T14:30:00.000Z", detail: { from_status: "pending_approval", to_status: "live" } },
      { source: "audit_log", id: "alog_fx_1", actor: "fixture-admin", action: "access_invited", object_type: "access_invitation", object_id: "inv_fx_2", at: "2026-11-20T15:00:00.000Z", detail: { app_role: "viewer", audience: "selected_v1" } },
    ],
    invitations: [
      { schema_version: SV, invitation_id: "inv_fx_1", email: "analyst.one@example.test", app_role: "viewer", audience: "selected_v1", invited_by: "fixture-admin", note: "Day-to-day use (synthetic)", created_at: "2026-11-18T15:00:00.000Z", expires_at: "2026-12-02T15:00:00.000Z", accepted_at: "2026-11-19T15:00:00.000Z", accepted_user_id: "fixture-viewer", revoked_at: null, revoked_by: null, revoke_reason: null },
      { schema_version: SV, invitation_id: "inv_fx_2", email: "analyst.two@example.test", app_role: "viewer", audience: "selected_v1", invited_by: "fixture-admin", note: null, created_at: "2026-11-20T15:00:00.000Z", expires_at: "2026-12-30T15:00:00.000Z", accepted_at: null, accepted_user_id: null, revoked_at: null, revoked_by: null, revoke_reason: null },
    ],
    grants: [
      { schema_version: SV, grant_id: "agr_fx_1", seq: 1, user_id: "fixture-viewer", action: "grant", app_role: "viewer", audience: "selected_v1", invitation_id: "inv_fx_1", actor: "fixture-viewer", reason: null, at: "2026-11-19T15:00:00.000Z" },
      { schema_version: SV, grant_id: "agr_fx_2", seq: 2, user_id: "fixture-researcher", action: "grant", app_role: "researcher", audience: "internal", invitation_id: null, actor: "fixture-admin", reason: null, at: "2026-11-01T15:00:00.000Z" },
    ],
    signals: signalBoard(),
    assessments: [
      { schema_version: SV, assessment_id: "aas_fx_live_v3", model_version_id: LIVE, target_id: "regular_60m", config_version: "audience-0.1", eligible_audience: "selected_v2", passing_slices: SLICE_OK,
        slice_results: [], failed_conditions: [], metrics: { n_slices: 24, n_passing: 2 }, as_of: "2026-12-05T23:00:00.000Z", created_at: "2026-12-05T23:00:00.000Z" },
      { schema_version: SV, assessment_id: "aas_fx_event_v2", model_version_id: SHADOW_READY, target_id: "regular_60m", config_version: "audience-0.1", eligible_audience: "selected_v2", passing_slices: SLICE_OK,
        slice_results: [], failed_conditions: [], metrics: { n_slices: 24, n_passing: 2 }, as_of: "2026-12-06T23:00:00.000Z", created_at: "2026-12-06T23:00:00.000Z" },
    ],
    seq: 0,
  };
}

const latestGrants = (s: BackOfficeStore) => {
  const out = new Map<string, AccessGrants>();
  for (const x of [...s.grants].sort((a, b) => a.seq - b.seq)) out.set(x.user_id, x);
  return [...out.values()];
};

function need(viewer: Viewer, role: keyof typeof ROLE_RANK) {
  if (ROLE_RANK[viewer.role] < ROLE_RANK[role]) throw new DataError("forbidden", "not allowed");
}

export function fixtureBackOffice(s: BackOfficeStore, admin: AdminStore): BackOfficeSource {
  const audit = (viewer: Viewer, action: string, object_type: string, object_id: string, detail: Record<string, unknown>) =>
    s.audit.unshift({ source: "audit_log", id: `alog_fx_n${++s.seq}`, actor: viewer.userId, action, object_type, object_id, at: new Date().toISOString(), detail });
  return {
    async signalBoard() {
      return s.signals;
    },
    async fvaBackOffice(target: FvaTarget) {
      const queue = target === "regular_60m"
        ? s.items.map((item) => {
            const rs = s.reviews.filter((r) => r.item_id === item.item_id);
            return { item, latest: rs[rs.length - 1] ?? null, n_reviews: rs.length };
          })
        : [];
      return { target, report: s.reports.find((r) => r.target_id === target) ?? null, drift: s.drift.filter((d) => d.target_id === target), queue };
    },
    async tagReview(viewer, itemId, cause: ErrorCause, followUp: FollowUp, note) {
      need(viewer, "researcher");
      if (!s.items.some((i) => i.item_id === itemId)) throw new DataError("invalid", "unknown review item");
      if (cause === "other" && !note?.trim()) throw new DataError("invalid", "\"Other\" needs a note");
      const review_id = `erv_fx_n${++s.seq}`;
      s.reviews.push({ schema_version: SV, review_id, item_id: itemId, cause, follow_up: followUp, note: note?.trim() || null, reviewer: viewer.userId, at: new Date().toISOString() });
      audit(viewer, "error_review_tagged", "error_review_item", itemId, { review_id, cause, follow_up: followUp });
      return { review_id };
    },
    async auditTrail(limit = 200) {
      return [...s.audit].sort((a, b) => b.at.localeCompare(a.at)).slice(0, limit);
    },
    async complianceRuns(limit = 20) {
      return [...s.compliance].sort((a, b) => b.as_of.localeCompare(a.as_of)).slice(0, limit);
    },
    async access() {
      return {
        invitations: s.invitations,
        current: latestGrants(s),
        history: [...s.grants].sort((a, b) => b.seq - a.seq),
        deployments: admin.deployments.filter((d) => d.state === "active"),
        assessments: s.assessments,
      };
    },
    async invite(viewer, email, role, audience, note) {
      need(viewer, "admin");
      const e = email.trim().toLowerCase();
      if (!/^[^@\s]+@[^@\s]+$/.test(e)) throw new DataError("invalid", "not an email address");
      if ((role === "viewer") === (audience === "internal")) throw new DataError("invalid", role === "viewer" ? "a viewer needs a visibility level" : "only viewers have a visibility level");
      if (s.invitations.some((i) => i.email === e && !i.accepted_at && !i.revoked_at)) throw new DataError("invalid", "an open invitation for this address already exists");
      const invitation_id = `inv_fx_n${++s.seq}`;
      s.invitations.push({ schema_version: SV, invitation_id, email: e, app_role: role as AccessInvitations["app_role"], audience, invited_by: viewer.userId, note: note ?? null, created_at: new Date().toISOString(),
        expires_at: new Date(Date.now() + 14 * 864e5).toISOString(), accepted_at: null, accepted_user_id: null, revoked_at: null, revoked_by: null, revoke_reason: null });
      audit(viewer, "access_invited", "access_invitation", invitation_id, { app_role: role, audience });
      return { invitation_id };
    },
    async changeAccess(viewer, userId, role, audience, reason) {
      need(viewer, "admin");
      if (userId === viewer.userId) throw new DataError("forbidden", "an admin cannot change their own access");
      if (!reason.trim()) throw new DataError("invalid", "a reason is required");
      if ((role === "viewer") === (audience === "internal")) throw new DataError("invalid", "a viewer needs a visibility level; other roles see everything");
      const grant_id = `agr_fx_n${++s.seq}`;
      s.grants.push({ schema_version: SV, grant_id, seq: s.grants.length + 1 + s.seq, user_id: userId, action: "change", app_role: role as AccessGrants["app_role"], audience, invitation_id: null, actor: viewer.userId, reason, at: new Date().toISOString() });
      audit(viewer, "access_changed", "access_grant", grant_id, { user_id: userId, app_role: role, audience, reason });
      return { grant_id };
    },
    async revokeAccess(viewer, userId, reason) {
      need(viewer, "admin");
      if (userId === viewer.userId) throw new DataError("forbidden", "an admin cannot revoke their own access");
      if (!reason.trim()) throw new DataError("invalid", "a reason is required");
      const grant_id = `agr_fx_n${++s.seq}`;
      s.grants.push({ schema_version: SV, grant_id, seq: s.grants.length + 1 + s.seq, user_id: userId, action: "revoke", app_role: "none", audience: "internal", invitation_id: null, actor: viewer.userId, reason, at: new Date().toISOString() });
      audit(viewer, "access_revoked", "access_grant", grant_id, { user_id: userId, reason });
      return { grant_id };
    },
    async setAudience(viewer, deploymentId, audience: Audience, slices, note) {
      need(viewer, "reviewer");
      if (!note.trim()) throw new DataError("invalid", "a note is required");
      const d = admin.deployments.find((x) => x.deployment_id === deploymentId);
      if (!d || d.state !== "active") throw new DataError("invalid", "only the active deployment can change its visibility level");
      const needed = TARGET_LEVEL[d.target_id] ?? "selected_v3";
      if (audience !== "internal") {
        const rank = (a: string) => ["internal", "selected_v1", "selected_v2", "selected_v3"].indexOf(a);
        if (rank(audience) < rank(needed)) throw new DataError("invalid", `audience_below_target_level: ${d.target_id} needs ${needed} or internal`);
        const a = s.assessments.find((x) => x.model_version_id === d.to_model_version_id);
        if (!a) throw new DataError("invalid", `audience_not_assessed: assess ${d.to_model_version_id} first`);
        if (a.eligible_audience === "internal" || rank(a.eligible_audience) < rank(audience)) throw new DataError("invalid", `audience_not_passed: ${a.eligible_audience}`);
        if (rank(needed) >= 2) {
          if (slices.length === 0) throw new DataError("invalid", "slices_required: choose the passing slices to open");
          const bad = slices.find((x) => !a.passing_slices.includes(x));
          if (bad) throw new DataError("invalid", `slice_not_passed: ${bad}`);
        }
      }
      d.state = "superseded";
      const dep = `dep_fx_n${++s.seq}`;
      admin.deployments.unshift({ ...d, deployment_id: dep, state: "active", from_model_version_id: d.to_model_version_id, approved_by: viewer.userId,
        approval_note: `audience ${d.audience} -> ${audience}: ${note}`, effective_at: new Date().toISOString(), audience, slices: audience === "internal" || slices.length === 0 ? null : { keys: slices } });
      audit(viewer, "deployment_audience_changed", "model_deployment", dep, { from_deployment_id: deploymentId, from_audience: d.audience, audience, slices });
      return { deployment_id: dep };
    },
  };
}
