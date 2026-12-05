// Fixture deal event for DP 2.17-2.18 (AC-44, AC-45). SYNTHETIC / fictional: a fictional acquisition by NVIDIA of a
// fictional target. The regulator has approved it but it has not closed, so the page must show approval and
// closing as two separate milestones; one event-outcome question and one conditional forecast hang off it.
import type { EventAnalysisVersions, EventMilestones, Events, EventSecurityLinks, PredictionSettlements, Predictions, PredictionTargets } from "contracts";

const SV = "contract-1.7" as const;
export const DEAL_EVENT_ID = "evt_fixture_deal_001";
const DEADLINE = "2027-01-01T04:59:00.000Z"; // 2026-12-31 23:59 ET
const LOCKED_SCENARIO = {
  target_definition_version: "td-0.2",
  quote_rule_version: "qr-0.1",
  benchmark_version_id: "bmv_semis_peer_ex_nvda_v1",
  calendar_version: "cal-2026.11",
  model_version_id: "scenario_only",
  calibration_version: null,
  schema_version: SV,
  sigma_model_version: null,
  sigma_hat_pp: null,
  threshold_k: null,
  threshold_pp: null,
  feature_set_version: "fs-0.2",
};

export function dealFixture(): {
  event: Events;
  links: EventSecurityLinks[];
  milestones: EventMilestones[];
  targets: PredictionTargets[];
  predictions: Predictions[];
  settlements: PredictionSettlements[];
  analyses: EventAnalysisVersions[];
} {
  const event: Events = {
    schema_version: SV,
    event_id: DEAL_EVENT_ID,
    category: "m_and_a",
    identity_key: "deal:co_nvda:co_fictional_target:2026-03-01",
    progress_status: "pending",
    evidence_status: "primary_confirmed",
    analysis_status: "partial",
    row_version: 4,
    first_seen_at: "2026-03-01T12:01:00.000Z",
  };
  const ms = (id: string, t: EventMilestones["milestone_type"], status: EventMilestones["status"], at: string, body?: string): EventMilestones => ({
    schema_version: SV,
    milestone_id: id,
    event_id: DEAL_EVENT_ID,
    milestone_type: t,
    decision_body: body ?? null,
    expected_at: status === "occurred" ? null : at,
    actual_at: status === "occurred" ? at : null,
    status,
    evidence_ids: status === "occurred" ? [`evd_fixture_${id}`] : [],
  });
  const milestones = [
    ms("ms_fixture_signed", "agreement_signed", "occurred", "2026-03-01T12:00:00.000Z"),
    ms("ms_fixture_clearance", "regulatory_clearance", "occurred", "2026-12-05T15:00:00.000Z", "Regulator (fictional)"),
    ms("ms_fixture_closing", "closing", "scheduled", "2026-12-18T21:00:00.000Z"),
  ];
  const targets: PredictionTargets[] = [
    {
      schema_version: SV,
      target_row_id: "tgt_evt_fixture_deal_close_v1",
      target_id: "event_outcome",
      target_definition_version: "td-0.2",
      track: "event_outcome",
      classes: ["closing_confirmed", "termination_confirmed", "no_confirmation"],
      output_kind: "scenarios",
      window_rule: { type: "event_deadline", grace_min: 60 },
      event_id: DEAL_EVENT_ID,
      question: "Will the deal close before 2026-12-31 23:59 ET? (fictional)",
      deadline_at: DEADLINE,
      deadline_tz: "America/New_York",
      confirm_sources: ["company_8k", "regulator_release", "court_order"],
      outcome_resolution: { resolving_milestones: ["closing", "termination"], min_confirmations: 1 },
      no_result_rule: "No resolving milestone by the deadline → no_confirmation (not unsettleable); source cannot be verified → unsettleable",
      invalid_rules_version: "inv-0.1",
    } as PredictionTargets,
    {
      schema_version: SV,
      target_row_id: "tgt_cond_fixture_deal_terminated_v1",
      target_id: "regular_to_close",
      target_definition_version: "td-0.2",
      track: "conditional_scenario",
      classes: ["outperform", "flat", "underperform"],
      threshold_rule: { type: "vol_scaled", k: 0.25, sigma_model: "sigma-0.1", on_missing_sigma: "abstain" },
      output_kind: "class_probs",
      window_rule: { start: "first_sync_qualifying_after_trigger", end: "official_close" },
      min_remaining_min: 15,
      event_id: DEAL_EVENT_ID,
      condition: {
        condition_event_id: DEAL_EVENT_ID,
        condition_outcome: "termination_confirmed",
        trigger_deadline_at: "2026-12-20T04:59:00+00:00",
        quote_rule_after_trigger: "measured from the first synchronized eligible quote after the trigger",
        inner_target_id: "regular_to_close",
      },
      invalid_rules_version: "inv-0.1",
    } as PredictionTargets,
  ];
  const base = {
    schema_version: SV,
    run_id: "run_nvda_fixture_deal",
    security_id: "sec_nvda",
    event_id: DEAL_EVENT_ID,
    is_primary: false,
    published_at: "2026-12-05T15:10:00.000Z",
    t0_benchmark_quote_ids: [],
  };
  const predictions: Predictions[] = [
    {
      ...base,
      prediction_id: "pred_fixture_deal_close",
      target_row_id: "tgt_evt_fixture_deal_close_v1",
      status: "published",
      probabilities: null,
      display_tier: "scenario_only",
      abstain_reason: "model_not_validated",
      sampling_rule: "event_first",
      scenarios: [
        { outcome: "closing_confirmed", label: "Closing publicly confirmed before the deadline" },
        { outcome: "termination_confirmed", label: "Termination publicly confirmed before the deadline" },
        { outcome: "no_confirmation", label: "No public confirmation before the deadline" },
      ],
      valid_until: DEADLINE,
      locked: LOCKED_SCENARIO,
    } as Predictions,
    {
      ...base,
      prediction_id: "pred_fixture_deal_terminated",
      target_row_id: "tgt_cond_fixture_deal_terminated_v1",
      status: "awaiting_trigger",
      probabilities: { outperform: 0.22, flat: 0.31, underperform: 0.47 },
      predicted_class: "underperform",
      sigma_hat_pp: 1.4,
      threshold_pp: 0.35,
      display_tier: "internal_shadow",
      sampling_rule: "on_demand",
      valid_until: "2026-12-20T04:59:00.000Z",
      locked: { ...LOCKED_SCENARIO, model_version_id: "mdl_fixture_event_v1", calibration_version: "cal-iso-0.1", sigma_model_version: "sigma-0.1", sigma_hat_pp: 1.4, threshold_k: 0.25, threshold_pp: 0.35 },
    } as Predictions,
  ];
  const links: EventSecurityLinks[] = [
    { schema_version: SV, event_id: DEAL_EVENT_ID, security_id: "sec_nvda", relation: "acquirer", exposure_note: "Acquirer (fictional deal)" } as EventSecurityLinks,
    { schema_version: SV, event_id: DEAL_EVENT_ID, security_id: "sec_amd", relation: "competitor", exposure_note: "Competes in the target's market (fictional)" } as EventSecurityLinks,
  ];
  // One analysis per linked security (fictional numbers): historical analogues (hc-0.1) and each company's own
  // cross-industry reading (D-42). AMD's analogue search falls back to the peer group and is still short.
  const analysis = (sec: string, hc: Record<string, unknown>, impact: Record<string, unknown>[]): EventAnalysisVersions =>
    ({
      schema_version: SV,
      analysis_id: `ana_fixture_deal_${sec}_v2`,
      event_id: DEAL_EVENT_ID,
      security_id: sec,
      analysis_version: 2,
      analysis_kind: "incremental",
      analysis_as_of: "2026-12-05T15:05:00.000Z",
      published_at: "2026-12-05T15:06:00.000Z",
      evidence_ids: ["evd_fixture_ms_fixture_clearance"],
      market_reaction: null,
      market_explanation: {
        status: "partial",
        observed_facts: [{ text: "Regulator approved the fictional deal; closing not yet confirmed", evidence_ids: ["evd_fixture_ms_fixture_clearance"], quote_ids: [] }],
        possible_drivers: [],
        counter_evidence: [],
        unexplained: ["No closing date confirmed by the company (fictional)"],
      },
      historical_cases: hc,
      impact,
      data_gaps: [],
      rule_version: "hc-0.1",
      model_versions: {},
      prediction_readiness: { event_outcome: { status: "ready", reason: "outcome_question_defined" }, stock_reaction: { status: "ready", reason: "market_inputs_valid" } },
    }) as unknown as EventAnalysisVersions;
  const imp = (template: string, kind: string, exposure: string, channel: string, direction: string, relation: string) => ({
    fact: "Regulatory clearance of the acquisition (fictional)",
    exposure,
    channel,
    relation,
    direction,
    horizon: "weeks",
    evidence_ids: ["evd_fixture_ms_fixture_clearance"],
    industry_template: template,
    interpretation: kind,
    rule_version: "xind-0.1",
  });
  const analyses = [
    analysis(
      "sec_nvda",
      {
        query_version: "hc-0.1",
        match_keys: { event_type: "m_and_a", subtype: "regulatory_clearance", industry_template: "semiconductor", market_state: "regular" },
        target_id: "regular_to_close",
        n: 11,
        period: { start: "2019-04-02T14:00:00Z", end: "2026-06-11T18:30:00Z" },
        case_ids: [],
        fallback_applied: false,
        fallback_level: "none",
        insufficient: false,
        median_relative_pp: 0.6,
        iqr_pp: 1.9,
        hit_share_positive: 0.64,
      },
      [imp("semiconductor", "direct_exposure", "Acquirer: integration cost and product scope", "deal_completion", "unknown", "acquirer")],
    ),
    analysis(
      "sec_amd",
      {
        query_version: "hc-0.1",
        match_keys: { event_type: "m_and_a", subtype: "regulatory_clearance", industry_template: "semiconductor", market_state: "regular" },
        target_id: "regular_to_close",
        n: 5,
        period: { start: "2021-02-01T15:00:00Z", end: "2025-09-03T17:00:00Z" },
        case_ids: [],
        fallback_applied: true,
        fallback_level: "peer_group",
        insufficient: true,
        median_relative_pp: null,
        iqr_pp: null,
        hit_share_positive: null,
      },
      [imp("semiconductor", "indirect_exposure", "Competitor in the target's market", "competitive_position", "negative", "competitor")],
    ),
  ];
  return { event, links, milestones, targets, predictions, settlements: [], analyses };
}
