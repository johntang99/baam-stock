import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { CHECK_LABEL } from "@/lib/data/backoffice-types";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const SOURCE_LABEL: Record<string, string> = { audit_log: "访问与合规", onboarding_audit: "新公司接入", model_review_events: "模型审批", alerts: "告警确认" };

// 研发后台 · 审计与合规 (DP 3.13; DC §10; MP 附录 B 疑似泄露材料): the daily compliance checks (restricted content,
// display licences) and one audit trail across access, visibility levels, review tags, onboarding, model approvals and
// alert acknowledgements. Read only; every row is append-only in the database.
export default async function Audit({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/audit");
  if (no) return no;
  const [c, a] = await Promise.all([attempt(() => db.complianceRuns(20)), attempt(() => db.auditTrail(200))]);
  if (!c.ok) return <Failed error={c.error} retry="/admin/audit" />;
  if (!a.ok) return <Failed error={a.error} retry="/admin/audit" />;
  const runs = c.data ?? [];
  const trail = a.data ?? [];
  const last = runs[0];
  return (
    <main>
      <h1>审计与合规</h1>
      <AdminNav current="/admin/audit" />
      <h2>合规检查</h2>
      {!last ? (
        <Empty>还没有合规检查（每个交易日收盘后由 compliance_check 运行）。</Empty>
      ) : (
        <section data-testid="compliance">
          <p>
            最近一次 {etDateTime(last.as_of)} ·{" "}
            <span className={`badge ${last.status === "pass" ? "ok" : "bad"}`} data-testid="compliance-status">
              {last.status === "pass" ? "全部通过" : `发现 ${last.findings.length} 项`}
            </span>{" "}
            · {last.config_version}
          </p>
          <ul data-testid="compliance-checks">
            {(last.checks as unknown as { check: string; severity: string; n_checked: number; n_findings: number }[]).map((x) => (
              <li key={x.check} data-testid={`check-${x.check}`}>
                {label(CHECK_LABEL, x.check)} · 检查 {x.n_checked} 项 · 发现 {x.n_findings}
                {x.n_findings > 0 && <span className="badge bad"> {x.severity}</span>}
              </li>
            ))}
          </ul>
          <h3>历次检查</h3>
          <ul data-testid="compliance-runs">
            {runs.map((r) => (
              <li key={r.compliance_run_id}>
                {etDateTime(r.as_of)} · {r.status === "pass" ? "通过" : `发现 ${r.findings.length} 项`}
                {(r.findings as unknown as { check: string; object_type: string; object_id: string; detail: Record<string, unknown> }[]).map((f) => (
                  <div key={`${f.check}-${f.object_id}`} className="muted" data-testid={`finding-${f.object_id}`}>
                    {label(CHECK_LABEL, f.check)} · {f.object_type} {f.object_id} · {JSON.stringify(f.detail)}
                  </div>
                ))}
              </li>
            ))}
          </ul>
          <p className="muted">检查只读；重新分类证据、撤下引用或取得展示授权由人决定并留痕。疑似泄露材料按运维手册交合规复核。</p>
        </section>
      )}
      <h2>审计日志（不可修改）</h2>
      {trail.length === 0 ? (
        <Empty>没有记录。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="audit-trail">
            <thead>
              <tr>
                <th>时间（ET）</th>
                <th>类别</th>
                <th>操作人</th>
                <th>动作</th>
                <th>对象</th>
                <th>详情</th>
              </tr>
            </thead>
            <tbody>
              {trail.map((t) => (
                <tr key={`${t.source}-${t.id}`} data-testid={`audit-${t.id}`}>
                  <td>{etDateTime(t.at)}</td>
                  <td>{label(SOURCE_LABEL, t.source)}</td>
                  <td>{t.actor ?? "—"}</td>
                  <td>{t.action}</td>
                  <td>
                    {t.object_type} {t.object_id}
                  </td>
                  <td className="muted">{JSON.stringify(t.detail)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
