// Fixture court case and docket milestone candidates (DP 2.20, AC-47). SYNTHETIC / fictional: a fictional patent case
// against NVIDIA. A reviewer accepts or rejects each candidate; only an accepted one becomes an event milestone.
import type { EventMilestones, Events, EventSecurityLinks } from "contracts";

import { DataError, ROLE_RANK } from "./types.ts";
import type { CandidateDecision, CandidateRow, Viewer } from "./types.ts";

const SV = "contract-1.4" as const;
export const CASE_EVENT_ID = "evt_fixture_case_001";

export function caseFixture(): { event: Events; links: EventSecurityLinks[]; candidates: CandidateRow[] } {
  const event: Events = {
    schema_version: SV,
    event_id: CASE_EVENT_ID,
    category: "litigation_regulatory",
    identity_key: "case:d.del.:1-26-cv-99001",
    progress_status: "pending",
    evidence_status: "primary_confirmed",
    analysis_status: "partial",
    row_version: 2,
    first_seen_at: "2026-10-01T19:05:00.000Z",
  };
  const c = (n: number, type: CandidateRow["milestone_type"], entry: number, title: string, filed: string): CandidateRow => ({
    schema_version: SV,
    candidate_id: `mcand_fixture_${n}`,
    docket_entry_id: `dkt_d.del._1-26-cv-99001_${entry}`,
    event_id: CASE_EVENT_ID,
    milestone_type: type,
    proposed_at: filed,
    status: "pending_review",
    reason: `Docket entry ${entry} is ${type} (D.Del. 1:26-cv-99001), awaiting manual confirmation`,
    reviewed_by: null,
    reviewed_at: null,
    review_note: null,
    milestone_id: null,
    created_at: filed,
    court: "D.Del.",
    case_number: "1:26-cv-99001",
    entry_no: entry,
    title,
  });
  return {
    event,
    links: [{ schema_version: SV, event_id: CASE_EVENT_ID, security_id: "sec_nvda", relation: "subject", exposure_note: "Defendant (fictional case)" } as EventSecurityLinks],
    candidates: [
      c(1, "order", 15, "ORDER granting 12 Motion to Stay (synthetic)", "2026-11-20T05:00:00.000Z"),
      c(2, "verdict", 31, "JURY VERDICT (synthetic)", "2026-12-04T05:00:00.000Z"),
    ],
  };
}

export function reviewFixture(
  cands: CandidateRow[],
  milestones: EventMilestones[],
  viewer: Viewer,
  id: string,
  decision: CandidateDecision,
  eventId?: string,
  note?: string,
): { milestone_id: string | null } {
  if (ROLE_RANK[viewer.role] < ROLE_RANK.reviewer) throw new DataError("forbidden", "reviewer or above");
  const c = cands.find((x) => x.candidate_id === id);
  if (!c) throw new DataError("invalid", `unknown candidate ${id}`);
  if (c.status !== "pending_review") throw new DataError("invalid", `candidate already ${c.status}`);
  const now = new Date().toISOString();
  if (decision === "rejected") {
    if (!note?.trim()) throw new DataError("invalid", "a rejection needs a note");
    Object.assign(c, { status: "rejected", reviewed_by: viewer.userId, reviewed_at: now, review_note: note });
    return { milestone_id: null };
  }
  const ev = eventId || c.event_id;
  if (!ev) throw new DataError("invalid", "accepting needs an event_id");
  const mid = `ms_fixture_${c.candidate_id}`;
  milestones.push({
    schema_version: SV,
    milestone_id: mid,
    event_id: ev,
    milestone_type: c.milestone_type,
    decision_body: c.court,
    expected_at: null,
    actual_at: c.proposed_at,
    status: "occurred",
    evidence_ids: [`evd_fixture_${c.candidate_id}`],
  });
  Object.assign(c, { status: "accepted", event_id: ev, milestone_id: mid, reviewed_by: viewer.userId, reviewed_at: now, review_note: note ?? null });
  return { milestone_id: mid };
}
