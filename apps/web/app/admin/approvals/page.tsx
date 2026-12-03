import Link from "next/link";

import { ActionForm } from "@/components/AdminActions";
import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { conditionText, GATE_LABEL, MODEL_STATUS_LABEL } from "@/lib/data/admin-types";
import { ROLE_RANK } from "@/lib/data/types";
import { denied } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const ACTION_LABEL: Record<string, string> = { enter_shadow: "Enter shadow", submit: "Submit for approval", approve: "Approve for live", reject: "Reject", rollback: "Roll back", retire: "Retire" };

// Approvals & rollback (DP 3.06; MP §2.2): researchers submit a model in shadow with a passing evaluation; a reviewer (not the
// submitter) approves with a note, which deploys it; a reviewer rolls an active deployment back with a reason.
// Nothing here is automatic.
export default async function Approvals({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/approvals");
  if (no) return no;
  const r = await attempt(() => db.approvals());
  if (!r.ok) return <Failed error={r.error} retry="/admin/approvals" />;
  const reviewer = ROLE_RANK[viewer.role] >= ROLE_RANK.reviewer;
  const { pending, submittable, deployments, events } = r.data;
  return (
    <main>
      <h1>Approvals &amp; rollback <span className="zh" lang="zh-CN">审批与回滚</span></h1>
      <AdminNav current="/admin/approvals" />
      <h2>Pending approval</h2>
      {pending.length === 0 ? (
        <Empty>No models pending approval.</Empty>
      ) : (
        <ul data-testid="pending">
          {pending.map((p) => (
            <li key={p.model.model_version_id} data-testid={`pending-${p.model.model_version_id}`}>
              <strong>{p.model.model_version_id}</strong> · submitted by {p.submitted?.actor ?? "—"} · {etDateTime(p.submitted?.at ?? null)} · evaluation{" "}
              {p.evaluation ? <Link href={`/admin/evaluations/${p.evaluation.evaluation_id}`}>{label(GATE_LABEL, p.evaluation.gate_result)}</Link> : "—"} · scope{" "}
              {JSON.stringify(p.model.scope ?? {})}
              {reviewer ? (
                <>
                  <br />
                  <ActionForm url={`/api/admin/models/${p.model.model_version_id}/approve`} label="Approve for live" testId={`approve-${p.model.model_version_id}`} noteLabel="Approval note (required)" needNote />
                  <ActionForm url={`/api/admin/models/${p.model.model_version_id}/reject`} label="Reject" testId={`reject-${p.model.model_version_id}`} noteLabel="Reason (required)" needNote danger />
                </>
              ) : (
                <span className="muted"> · needs reviewer approval</span>
              )}
            </li>
          ))}
        </ul>
      )}
      <h2>Ready to submit (in shadow test)</h2>
      {submittable.length === 0 ? (
        <Empty>No models in shadow test.</Empty>
      ) : (
        <ul data-testid="submittable">
          {submittable.map((s) => {
            const e = s.latest;
            return (
              <li key={s.model.model_version_id} data-testid={`submittable-${s.model.model_version_id}`}>
                <strong>{s.model.model_version_id}</strong> · shadow {s.sessions}/{s.needed} trading days · latest evaluation{" "}
                {e ? <Link href={`/admin/evaluations/${e.evaluation_id}`}>{label(GATE_LABEL, e.gate_result)}</Link> : "—"}
                {e && e.failed_conditions.length > 0 && <span className="muted"> ({e.failed_conditions.map(conditionText).join("; ")})</span>}
                {e && (
                  <>
                    <br />
                    <ActionForm url={`/api/admin/models/${s.model.model_version_id}/submit`} label="Submit for approval" testId={`submit-${s.model.model_version_id}`} extra={{ evaluation_id: e.evaluation_id }} />
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <h2>Deployments</h2>
      {deployments.length === 0 ? (
        <Empty>No deployments yet.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="deployments">
            <thead>
              <tr>
                <th>Deployment</th>
                <th>Target</th>
                <th>From → to</th>
                <th>Visibility tier</th>
                <th>Approved by</th>
                <th>Effective</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {deployments.map((d) => (
                <tr key={d.deployment_id} data-testid={`dep-${d.deployment_id}`}>
                  <td>{d.deployment_id}</td>
                  <td>{d.target_id}</td>
                  <td>
                    {d.from_model_version_id ?? "—"} → <strong>{d.to_model_version_id}</strong>
                  </td>
                  <td>{d.audience}</td>
                  <td>
                    {d.approved_by}
                    <br />
                    <span className="muted">{d.approval_note}</span>
                  </td>
                  <td>{etDateTime(d.effective_at)}</td>
                  <td>
                    <span className={`badge ${d.state === "active" ? "ok" : d.state === "rolled_back" ? "bad" : ""}`}>{d.state}</span>
                    {d.rollback_reason && <span className="muted"> {d.rollback_reason}</span>}
                  </td>
                  <td>
                    {reviewer && d.state === "active" && (
                      <ActionForm url={`/api/admin/deployments/${d.deployment_id}/rollback`} label="Roll back" testId={`rollback-${d.deployment_id}`} noteLabel="Rollback reason (required)" needNote danger />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Review log (immutable)</h2>
      <ul data-testid="review-log">
        {events.map((e) => (
          <li key={e.review_event_id}>
            {etDateTime(e.at)} · {label(ACTION_LABEL, e.action)} · {e.model_version_id} · {label(MODEL_STATUS_LABEL, e.from_status)} → {label(MODEL_STATUS_LABEL, e.to_status)} ·{" "}
            {e.actor}
            {e.note && <span className="muted"> · {e.note}</span>}
          </li>
        ))}
      </ul>
    </main>
  );
}
