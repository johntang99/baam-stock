import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Failed } from "@/components/States";
import { GATE_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Research admin overview (DP 3.07): what is live, what is in shadow, what waits for approval, latest runs and evaluations.
export default async function AdminHome({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin");
  if (no) return no;
  const r = await attempt(async () => ({ ap: await db.approvals(), runs: await db.trainingRuns(5), evs: await db.evaluations() }));
  return (
    <main>
      <h1>Research admin <span className="zh" lang="zh-CN">研发后台</span></h1>
      <AdminNav current="/admin" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin" />
      ) : (
        <>
          <section className="grid" data-testid="admin-summary">
            <div className="card">
              <h3>Live models</h3>
              {r.data.ap.deployments.filter((d) => d.state === "active").map((d) => (
                <p key={d.deployment_id} data-testid={`live-${d.target_id}`}>
                  {d.target_id}: <Link href={`/admin/models?a=${d.to_model_version_id}`}>{d.to_model_version_id}</Link>
                  <br />
                  <span className="muted">
                    {d.audience} · effective {etDateTime(d.effective_at)} · approved by {d.approved_by}
                  </span>
                </p>
              ))}
              {!r.data.ap.deployments.some((d) => d.state === "active") && <p className="muted">No model has been approved for live yet: forecasts all show "model under validation".</p>}
            </div>
            <div className="card">
              <h3>Shadow tests</h3>
              <p>
                <Link href="/admin/shadow">{r.data.ap.submittable.length} models</Link>
              </p>
            </div>
            <div className="card">
              <h3>Pending approval</h3>
              <p>
                <Link href="/admin/approvals">{r.data.ap.pending.length} pending</Link>
              </p>
            </div>
          </section>
          <h2>Recent training runs</h2>
          <ul>
            {r.data.runs.map((t) => (
              <li key={t.training_run_id}>
                <Link href={`/admin/runs/${t.training_run_id}`}>{t.training_run_id}</Link> · {t.status} · {etDateTime(t.started_at)}
              </li>
            ))}
          </ul>
          <h2>Recent evaluations</h2>
          <ul>
            {r.data.evs.slice(0, 5).map((e) => (
              <li key={e.evaluation_id}>
                <Link href={`/admin/evaluations/${e.evaluation_id}`}>{e.evaluation_id}</Link> · {label(GATE_LABEL, e.gate_result)} ·{" "}
                <span className="muted">{e.candidate_model_version_id} vs {e.comparator_model_version_id}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
