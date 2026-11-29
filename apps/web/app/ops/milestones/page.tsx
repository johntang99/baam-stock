import Link from "next/link";

import { CandidateReview } from "@/components/CandidateReview";
import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import { etDateTime, label, MILESTONE_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const ST: Record<string, string> = { pending_review: "待审核", accepted: "已确认", rejected: "已拒绝" };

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
        里程碑候选审核 <small className="muted">{all ? <Link href="/ops/milestones">只看待审核</Link> : <Link href="/ops/milestones?all=1">看全部</Link>}</small>
      </h1>
      <p className="muted">法院案卷中的命令、判决、裁决只作为候选；审核人确认后才写入事件里程碑。{canReview ? "" : "（审核需要 reviewer 角色）"}</p>
      {!r.ok ? (
        <Failed error={r.error} retry="/ops/milestones" />
      ) : r.data.length === 0 ? (
        <Empty>没有待审核的候选。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="candidates-table">
            <thead>
              <tr>
                <th>案件</th>
                <th>条目</th>
                <th>候选里程碑</th>
                <th>提交日期</th>
                <th>状态</th>
                <th>操作</th>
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
                      <Link href={`/events/${c.event_id}`}>查看事件</Link>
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
