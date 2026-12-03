import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { CHECK_LABEL } from "@/lib/data/backoffice-types";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const SOURCE_LABEL: Record<string, string> = { audit_log: "Access & compliance", onboarding_audit: "Company onboarding", model_review_events: "Model approval", alerts: "Alert acknowledgement" };

// Research admin · audit & compliance (DP 3.13; DC §10; MP appendix B suspected leaked material): the daily compliance checks (restricted content,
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
      <h1>Audit &amp; compliance <span className="zh" lang="zh-CN">审计与合规</span></h1>
      <AdminNav current="/admin/audit" />
      <h2>Compliance checks</h2>
      {!last ? (
        <Empty>No compliance checks yet (compliance_check runs after each trading day closes).</Empty>
      ) : (
        <section data-testid="compliance">
          <p>
            Latest {etDateTime(last.as_of)} ·{" "}
            <span className={`badge ${last.status === "pass" ? "ok" : "bad"}`} data-testid="compliance-status">
              {last.status === "pass" ? "All passed" : `${last.findings.length} findings`}
            </span>{" "}
            · {last.config_version}
          </p>
          <ul data-testid="compliance-checks">
            {(last.checks as unknown as { check: string; severity: string; n_checked: number; n_findings: number }[]).map((x) => (
              <li key={x.check} data-testid={`check-${x.check}`}>
                {label(CHECK_LABEL, x.check)} · checked {x.n_checked} · findings {x.n_findings}
                {x.n_findings > 0 && <span className="badge bad"> {x.severity}</span>}
              </li>
            ))}
          </ul>
          <h3>Past checks</h3>
          <ul data-testid="compliance-runs">
            {runs.map((r) => (
              <li key={r.compliance_run_id}>
                {etDateTime(r.as_of)} · {r.status === "pass" ? "Passed" : `${r.findings.length} findings`}
                {(r.findings as unknown as { check: string; object_type: string; object_id: string; detail: Record<string, unknown> }[]).map((f) => (
                  <div key={`${f.check}-${f.object_id}`} className="muted" data-testid={`finding-${f.object_id}`}>
                    {label(CHECK_LABEL, f.check)} · {f.object_type} {f.object_id} · {JSON.stringify(f.detail)}
                  </div>
                ))}
              </li>
            ))}
          </ul>
          <p className="muted">Checks are read-only; reclassifying evidence, removing citations or obtaining display licenses are human decisions and are logged. Suspected leaked material goes to compliance review per the runbook.</p>
        </section>
      )}
      <h2>Audit log (immutable)</h2>
      {trail.length === 0 ? (
        <Empty>No records.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="audit-trail">
            <thead>
              <tr>
                <th>Time (ET)</th>
                <th>Category</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Object</th>
                <th>Detail</th>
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
