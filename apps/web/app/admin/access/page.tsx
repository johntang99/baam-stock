import { AdminNav } from "@/components/AdminNav";
import { AccessForm, AudienceForm, InviteForm } from "@/components/BackOfficeForms";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { AUDIENCE_LABEL, TARGET_LEVEL } from "@/lib/data/backoffice-types";
import { ROLE_RANK } from "@/lib/data/types";
import { conditionText } from "@/lib/data/admin-types";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// 研发后台 · 可见层级与账号 (DP 3.10; D-33, MP §12; AC-31). Internal use only: v1..v3 are levels of the internal
// daily-use pages. A reviewer opens a level for the live model only up to what its latest assessment passed (and,
// from v2, only the passing slices); an admin invites accounts and changes or revokes them. Every change is audited.
export default async function Access({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/access");
  if (no) return no;
  const r = await attempt(() => db.access());
  if (!r.ok) return <Failed error={r.error} retry="/admin/access" />;
  const { invitations, current, history, deployments, assessments } = r.data ?? { invitations: [], current: [], history: [], deployments: [], assessments: [] };
  const admin = ROLE_RANK[viewer.role] >= ROLE_RANK.admin;
  const reviewer = ROLE_RANK[viewer.role] >= ROLE_RANK.reviewer;
  return (
    <main>
      <h1>可见层级与账号</h1>
      <AdminNav current="/admin/access" />
      <p className="muted">
        仅限内部团队使用。研发人员（researcher 及以上）始终看到全部；日常使用账号（viewer）按层级看到：v1 证据、解释、情景与预期波动；v2 再加方向概率，但只在评估通过的切片（证券 × 时段 ×
        有无新闻）；v3 其他目标。未开放的目标在日常页面显示"模型验证中，仅展示行情与证据"。
      </p>
      <h2>线上模型的可见层级</h2>
      {deployments.length === 0 ? (
        <Empty>没有线上部署。</Empty>
      ) : (
        <ul data-testid="levels">
          {deployments.map((d) => {
            const a = assessments.find((x) => x.model_version_id === d.to_model_version_id);
            const keys = ((d.slices as { keys?: string[] } | null)?.keys ?? []) as string[];
            const need = TARGET_LEVEL[d.target_id] ?? "selected_v3";
            return (
              <li key={d.deployment_id} data-testid={`level-${d.deployment_id}`}>
                <strong>{d.target_id}</strong> · {d.to_model_version_id} · 当前{" "}
                <span className={`badge ${d.audience === "internal" ? "" : "ok"}`} data-testid={`level-${d.deployment_id}-audience`}>
                  {label(AUDIENCE_LABEL, d.audience)}
                </span>
                {keys.length > 0 && <span data-testid={`level-${d.deployment_id}-slices`}> · 开放切片 {keys.join("、")}</span>} · 该目标需要 {AUDIENCE_LABEL[need]}
                <br />
                {a ? (
                  <span data-testid={`level-${d.deployment_id}-assessment`}>
                    最近评估 {a.assessment_id}（{etDateTime(a.as_of)}）：可开放到 {label(AUDIENCE_LABEL, a.eligible_audience)}
                    {a.passing_slices.length > 0 && `，通过切片 ${a.passing_slices.join("、")}`}
                    {a.failed_conditions.length > 0 && <span className="muted">（未通过：{a.failed_conditions.map(conditionText).join("；")}）</span>}
                  </span>
                ) : (
                  <span className="muted">还没有可见层级评估（sr audience {d.to_model_version_id}）</span>
                )}
                {reviewer && <AudienceForm deploymentId={d.deployment_id} sliced={need !== "selected_v1"} passing={a?.passing_slices ?? []} current={keys} />}
              </li>
            );
          })}
        </ul>
      )}
      <h2>账号（邀请制）</h2>
      {!admin ? (
        <p className="muted">账号与邀请只有管理员（admin）可见。</p>
      ) : (
        <>
          <InviteForm />
          <h3>邀请</h3>
          {invitations.length === 0 ? (
            <Empty>没有邀请。</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="invitations">
                <thead>
                  <tr>
                    <th>邮箱</th>
                    <th>角色</th>
                    <th>层级</th>
                    <th>邀请人</th>
                    <th>状态</th>
                    <th>有效至</th>
                  </tr>
                </thead>
                <tbody>
                  {invitations.map((i) => (
                    <tr key={i.invitation_id} data-testid={`inv-${i.email}`}>
                      <td>{i.email}</td>
                      <td>{i.app_role}</td>
                      <td>{i.app_role === "viewer" ? i.audience : "—"}</td>
                      <td>{i.invited_by}</td>
                      <td>{i.accepted_at ? `已接受 ${etDateTime(i.accepted_at)}` : i.revoked_at ? `已撤回：${i.revoke_reason}` : "待接受"}</td>
                      <td>{etDateTime(i.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3>当前权限</h3>
          <ul data-testid="grants">
            {current.map((g) => (
              <li key={g.user_id} data-testid={`grant-${g.user_id}`}>
                <strong>{g.user_id}</strong> · {g.app_role === "none" ? <span className="badge bad">已撤销</span> : g.app_role}
                {g.app_role === "viewer" && ` · ${g.audience}`} · {etDateTime(g.at)}
                {g.user_id !== viewer.userId && <AccessForm userId={g.user_id} role={g.app_role} audience={g.audience} />}
              </li>
            ))}
          </ul>
          <details>
            <summary>权限变更记录（不可修改）</summary>
            <ul data-testid="grant-history">
              {history.map((g) => (
                <li key={g.grant_id}>
                  {etDateTime(g.at)} · {g.user_id} · {g.action} → {g.app_role}
                  {g.app_role === "viewer" && ` ${g.audience}`} · {g.actor}
                  {g.reason && <span className="muted"> · {g.reason}</span>}
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </main>
  );
}
