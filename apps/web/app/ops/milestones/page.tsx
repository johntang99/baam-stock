import Link from "next/link";

import { CandidateReview } from "@/components/CandidateReview";
import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import { etDateTime, label, MILESTONE_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const ST: Record<string, string> = { pending_review: "Pending review", accepted: "Confirmed", rejected: "Rejected" };

// Docket milestone candidates (DP 2.20; AC-47): order / judgment / verdict entries wait here until a reviewer
// confirms them; only then do they become event milestones (and can settle event questions).
export default async function Milestones({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) return <Failed error={new DataError("forbidden", "researcher+")} retry="/ops/milestones" />;
  const all = first(sp.all) === "1";
  const r = await attempt(() => db.milestoneCandidates(all ? undefined : "pending_review"));
  const canReview = ROLE_RANK[viewer.role] >= ROLE_RANK.reviewer;
  return (
    <main>
      <h1>
        Milestone candidate review <span className="zh" lang="zh-CN">里程碑候选审核</span> <small className="muted">{all ? <Link href="/ops/milestones">Pending only</Link> : <Link href="/ops/milestones?all=1">Show all</Link>}</small>
      </h1>
      <p className="muted">Orders, judgments and verdicts from court dockets are only candidates; they become event milestones once a reviewer confirms them.{canReview ? "" : " (Reviewing requires the reviewer role.)"}</p>
      {!r.ok ? (
        <Failed error={r.error} retry="/ops/milestones" />
      ) : r.data.length === 0 ? (
        <Empty>No candidates pending review.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="candidates-table">
            <thead>
              <tr>
                <th>Case</th>
                <th>Entry</th>
                <th>Candidate milestone</th>
                <th>Proposed</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {r.data.map((c) => (
                <tr key={c.candidate_id} data-testid={`cand-${c.candidate_id}`} data-status={c.status}>
                  <td>
                    {c.court} {c.case_number}
                  </td>
                  <td>
                    #{c.entry_no} {c.title}
                  </td>
                  <td>{label(MILESTONE_LABEL, c.milestone_type)}</td>
                  <td>{etDateTime(c.proposed_at)}</td>
                  <td>
                    {ST[c.status] ?? c.status}
                    {c.reviewed_by ? <small className="muted"> · {c.reviewed_by}</small> : null}
                  </td>
                  <td>
                    {c.status === "pending_review" && canReview ? (
                      <CandidateReview id={c.candidate_id} eventId={c.event_id ?? null} />
                    ) : c.milestone_id && c.event_id ? (
                      <Link href={`/events/${c.event_id}`}>View event</Link>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
