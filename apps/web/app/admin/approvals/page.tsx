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

const ACTION_LABEL: Record<string, string> = { enter_shadow: "进入影子", submit: "提交审批", approve: "批准上线", reject: "拒绝", rollback: "回滚", retire: "退役" };

// 审批与回滚 (DP 3.06; MP §2.2): researchers submit a model in shadow with a passing evaluation; a reviewer (not the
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
      <h1>审批与回滚</h1>
      <AdminNav current="/admin/approvals" />
      <h2>待审批</h2>
      {pending.length === 0 ? (
        <Empty>没有待审批的模型。</Empty>
      ) : (
        <ul data-testid="pending">
          {pending.map((p) => (
            <li key={p.model.model_version_id} data-testid={`pending-${p.model.model_version_id}`}>
              <strong>{p.model.model_version_id}</strong> · 提交人 {p.submitted?.actor ?? "—"} · {etDateTime(p.submitted?.at ?? null)} · 评估{" "}
              {p.evaluation ? <Link href={`/admin/evaluations/${p.evaluation.evaluation_id}`}>{label(GATE_LABEL, p.evaluation.gate_result)}</Link> : "—"} · 生效范围{" "}
              {JSON.stringify(p.model.scope ?? {})}
              {reviewer ? (
                <>
                  <br />
                  <ActionForm url={`/api/admin/models/${p.model.model_version_id}/approve`} label="批准上线" testId={`approve-${p.model.model_version_id}`} noteLabel="审批意见（必填）" needNote />
                  <ActionForm url={`/api/admin/models/${p.model.model_version_id}/reject`} label="拒绝" testId={`reject-${p.model.model_version_id}`} noteLabel="原因（必填）" needNote danger />
                </>
              ) : (
                <span className="muted"> · 需要审核人（reviewer）批准</span>
              )}
            </li>
          ))}
        </ul>
      )}
      <h2>可提交（影子测试中）</h2>
      {submittable.length === 0 ? (
        <Empty>没有处于影子测试的模型。</Empty>
      ) : (
        <ul data-testid="submittable">
          {submittable.map((s) => {
            const e = s.latest;
            return (
              <li key={s.model.model_version_id} data-testid={`submittable-${s.model.model_version_id}`}>
                <strong>{s.model.model_version_id}</strong> · 影子 {s.sessions}/{s.needed} 个交易日 · 最近评估{" "}
                {e ? <Link href={`/admin/evaluations/${e.evaluation_id}`}>{label(GATE_LABEL, e.gate_result)}</Link> : "—"}
                {e && e.failed_conditions.length > 0 && <span className="muted"> （{e.failed_conditions.map(conditionText).join("；")}）</span>}
                {e && (
                  <>
                    <br />
                    <ActionForm url={`/api/admin/models/${s.model.model_version_id}/submit`} label="提交审批" testId={`submit-${s.model.model_version_id}`} extra={{ evaluation_id: e.evaluation_id }} />
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <h2>部署</h2>
      {deployments.length === 0 ? (
        <Empty>还没有部署。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="deployments">
            <thead>
              <tr>
                <th>部署</th>
                <th>目标</th>
                <th>从 → 到</th>
                <th>可见层级</th>
                <th>审批</th>
                <th>生效</th>
                <th>状态</th>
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
                      <ActionForm url={`/api/admin/deployments/${d.deployment_id}/rollback`} label="回滚" testId={`rollback-${d.deployment_id}`} noteLabel="回滚原因（必填）" needNote danger />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>审批记录（不可修改）</h2>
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
