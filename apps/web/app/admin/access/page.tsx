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

// Research admin · visibility & accounts (DP 3.10; D-33, MP §12; AC-31). Internal use only: v1..v3 are levels of the internal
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
      <h1>Visibility &amp; accounts <span className="zh" lang="zh-CN">可见层级与账号</span></h1>
      <AdminNav current="/admin/access" />
      <p className="muted">
        Internal team use only. Research staff (researcher and above) always see everything; everyday accounts (viewer) see by tier: v1 evidence, explanations, scenarios and expected move;
        v2 adds direction probability, but only in slices that passed evaluation (security × session × news/no news); v3 other targets. Targets not yet open show "Model under validation; market data and evidence only" on everyday pages.
      </p>
      <h2>Visibility tiers of live models</h2>
      {deployments.length === 0 ? (
        <Empty>No live deployments.</Empty>
      ) : (
        <ul data-testid="levels">
          {deployments.map((d) => {
            const a = assessments.find((x) => x.model_version_id === d.to_model_version_id);
            const keys = ((d.slices as { keys?: string[] } | null)?.keys ?? []) as string[];
            const need = TARGET_LEVEL[d.target_id] ?? "selected_v3";
            return (
              <li key={d.deployment_id} data-testid={`level-${d.deployment_id}`}>
                <strong>{d.target_id}</strong> · {d.to_model_version_id} · current{" "}
                <span className={`badge ${d.audience === "internal" ? "" : "ok"}`} data-testid={`level-${d.deployment_id}-audience`}>
                  {label(AUDIENCE_LABEL, d.audience)}
                </span>
                {keys.length > 0 && <span data-testid={`level-${d.deployment_id}-slices`}> · open slices {keys.join(", ")}</span>} · this target needs {AUDIENCE_LABEL[need]}
                <br />
                {a ? (
                  <span data-testid={`level-${d.deployment_id}-assessment`}>
                    Latest assessment {a.assessment_id} ({etDateTime(a.as_of)}): can open to {label(AUDIENCE_LABEL, a.eligible_audience)}
                    {a.passing_slices.length > 0 && `, passing slices ${a.passing_slices.join(", ")}`}
                    {a.failed_conditions.length > 0 && <span className="muted"> (failed: {a.failed_conditions.map(conditionText).join("; ")})</span>}
                  </span>
                ) : (
                  <span className="muted">No visibility tier assessment yet (sr audience {d.to_model_version_id})</span>
                )}
                {reviewer && <AudienceForm deploymentId={d.deployment_id} sliced={need !== "selected_v1"} passing={a?.passing_slices ?? []} current={keys} />}
              </li>
            );
          })}
        </ul>
      )}
      <h2>Accounts (invitation only)</h2>
      {!admin ? (
        <p className="muted">Accounts and invitations are visible to admins only.</p>
      ) : (
        <>
          <InviteForm />
          <h3>Invitations</h3>
          {invitations.length === 0 ? (
            <Empty>No invitations.</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="invitations">
                <thead>
                  <tr>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Tier</th>
                    <th>Invited by</th>
                    <th>Status</th>
                    <th>Expires</th>
                  </tr>
                </thead>
                <tbody>
                  {invitations.map((i) => (
                    <tr key={i.invitation_id} data-testid={`inv-${i.email}`}>
                      <td>{i.email}</td>
                      <td>{i.app_role}</td>
                      <td>{i.app_role === "viewer" ? i.audience : "—"}</td>
                      <td>{i.invited_by}</td>
                      <td>{i.accepted_at ? `Accepted ${etDateTime(i.accepted_at)}` : i.revoked_at ? `Withdrawn: ${i.revoke_reason}` : "Awaiting acceptance"}</td>
                      <td>{etDateTime(i.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3>Current access</h3>
          <ul data-testid="grants">
            {current.map((g) => (
              <li key={g.user_id} data-testid={`grant-${g.user_id}`}>
                <strong>{g.user_id}</strong> · {g.app_role === "none" ? <span className="badge bad">Revoked</span> : g.app_role}
                {g.app_role === "viewer" && ` · ${g.audience}`} · {etDateTime(g.at)}
                {g.user_id !== viewer.userId && <AccessForm userId={g.user_id} role={g.app_role} audience={g.audience} />}
              </li>
            ))}
          </ul>
          <details>
            <summary>Access change log (immutable)</summary>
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
