// Display helpers. Storage is UTC; pages show America/New_York (CLAUDE.md time rule).
const ET = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const ET_TIME = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hour12: false });

export function etDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET.format(d).replace(",", "")} ET`;
}

export function etTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET_TIME.format(d)} ET`;
}

const ET_SEC = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

/** hh:mm:ss ET (collection item times, DP 2.26). */
export function etSeconds(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET_SEC.format(d)} ET`;
}

export function pct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

export function pp(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}pp`;
}

export const QUALITY_LABEL: Record<string, string> = { ok: "OK", partial: "Partial", stale: "Stale", failed: "Failed" };
export const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  partial: "Partly done",
  failed: "Failed",
  cancelled: "Cancelled",
  pending: "Pending",
  skipped: "Skipped",
  retry_wait: "Waiting to retry",
  published: "Published",
  settled: "Settled",
  abstained: "Abstained",
  unsettleable: "Cannot settle",
  awaiting_settlement: "Awaiting settlement",
  awaiting_trigger: "Awaiting trigger",
  not_triggered: "Not triggered (excluded from hit rate)",
  dead: "Dead letter",
};
export const CLASS_LABEL: Record<string, string> = {
  outperform: "Outperform",
  flat: "Flat",
  underperform: "Underperform",
  closing_confirmed: "Closing confirmed",
  termination_confirmed: "Termination confirmed",
  license_confirmed: "License confirmed",
  denial_confirmed: "Denial confirmed",
  no_confirmation: "No public confirmation by deadline",
};

// DC §3.4 event_milestones.milestone_type. An approval and a closing are different milestones (AC-44).
export const MILESTONE_LABEL: Record<string, string> = {
  agreement_signed: "Agreement signed",
  shareholder_vote: "Shareholder vote",
  regulatory_filing: "Regulatory filing",
  regulatory_clearance: "Regulatory clearance",
  closing: "Closing",
  termination: "Termination",
  complaint_filed: "Complaint filed",
  hearing: "Hearing",
  order: "Court order",
  verdict: "Verdict",
  appeal: "Appeal",
  settlement: "Settlement",
  official_statement: "Official statement",
  proposed_rule: "Proposed rule",
  comment_period_end: "Comment period ends",
  rule_published: "Rule published",
  rule_effective: "Rule effective",
  enforcement_action: "Enforcement action",
  license_applied: "License applied",
  license_granted: "License granted",
  license_denied: "License denied",
  shipment_confirmed: "Shipment confirmed",
  board_announcement: "Board announcement",
  guidance_update: "Guidance update",
};
export const MILESTONE_STATUS_LABEL: Record<string, string> = {
  scheduled: "Scheduled",
  occurred: "Occurred",
  delayed: "Delayed",
  cancelled: "Cancelled",
};
export const TRACK_LABEL: Record<string, string> = {
  stock_reaction: "Stock reaction",
  event_outcome: "Event outcome",
  conditional_scenario: "Conditional forecast",
};
export const TARGET_LABEL: Record<string, string> = {
  tgt_regular_60m_v1: "60-min direction",
  tgt_regular_60m_move_v1: "60-min move size",
  tgt_regular_to_close_v1: "To close",
  tgt_next_regular_session_v1: "Next regular session",
  regular_60m: "60-min direction",
  regular_60m_move: "60-min move size",
  regular_to_close: "To close",
  next_regular_session: "Next regular session",
  event_outcome: "Event outcome",
  tgt_close_1d_v1: "Next trading day (close)",
  tgt_close_5d_v1: "5 trading days (close)",
  tgt_close_20d_v1: "20 trading days (close)",
  close_1d: "Next trading day (close)",
  close_5d: "5 trading days (close)",
  close_20d: "20 trading days (close)",
};

export const label = (m: Record<string, string>, k: string | null | undefined): string => (k ? (m[k] ?? k) : "—");

// onboarding stages (MP §3 A)
export const STAGE_LABEL: Record<string, string> = {
  draft: "① Enter ticker",
  profile_review: "② Profile review",
  sources_configured: "③ Sources & benchmarks",
  backfilling: "④ History backfill",
  data_validated: "⑤ Data validation",
  training: "⑥ Training",
  shadow: "⑦ Shadow",
  active: "⑧ Live",
  blocked: "Blocked",
  rejected: "Rejected",
  paused: "Paused",
};

