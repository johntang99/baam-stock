import Link from "next/link";

import { PostButton } from "@/components/OpsButtons";
import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import { etDateTime, label, STATUS_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const SEV: Record<string, string> = { info: "", warning: "warn", critical: "bad" };

// Job queue and alerts (DP 2.12; DC jobs, alerts; GET /api/ops/jobs, /api/ops/alerts; POST ack / requeue).
export default async function Jobs({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher) return <Failed error={new DataError("forbidden", "researcher+")} retry="/ops/jobs" />;
  const status = first(sp.status);
  const showAll = first(sp.alerts) === "all";
  const [al, jb] = await Promise.all([attempt(() => db.alerts(!showAll)), attempt(() => db.jobs(status, 100))]);
  const admin = ROLE_RANK[viewer.role] >= ROLE_RANK.admin;
  return (
    <main>
      <h1>
        Jobs & alerts <span className="zh" lang="zh-CN">任务与告警</span>
      </h1>
      <h2>
        Alerts <small className="muted">{showAll ? <Link href="/ops/jobs">Open only</Link> : <Link href="/ops/jobs?alerts=all">Show all</Link>}</small>
      </h2>
      {!al.ok ? (
        <Failed error={al.error} retry="/ops/jobs" />
      ) : al.data.length === 0 ? (
        <Empty>No open alerts.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="alerts-table">
            <thead>
              <tr>
                <th>Severity</th>
                <th>Kind</th>
                <th>Ref</th>
                <th>Opened</th>
                <th>Message</th>
                <th>Acknowledged</th>
                <th>Resolved</th>
              </tr>
            </thead>
            <tbody>
              {al.data.map((a) => {
                const ackAt = (a as typeof a & { acknowledged_at?: string | null }).acknowledged_at ?? null;
                return (
                  <tr key={a.alert_id} data-testid={`alert-${a.alert_id}`}>
                    <td>
                      <span className={`badge ${SEV[a.severity]}`}>{a.severity}</span>
                    </td>
                    <td>{a.kind}</td>
                    <td>{a.ref ?? "—"}</td>
                    <td>{etDateTime(a.opened_at)}</td>
                    <td>{a.message}</td>
                    <td>
                      {a.acknowledged_by ? (
                        <span data-testid="acked">
                          {a.acknowledged_by} · {etDateTime(ackAt)}
                        </span>
                      ) : (
                        <PostButton url={`/api/ops/alerts/${a.alert_id}/ack`} label="Acknowledge" testId={`ack-${a.alert_id}`} />
                      )}
                    </td>
                    <td>{a.resolved_at ? etDateTime(a.resolved_at) : "Open"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <h2>Job queue</h2>
      {!jb.ok ? (
        <Failed error={jb.error} retry="/ops/jobs" />
      ) : (
        <>
          <p className="row" data-testid="job-counts">
            <Link href="/ops/jobs">All</Link>
            {Object.entries(jb.data.counts).map(([k, n]) => (
              <Link key={k} href={`/ops/jobs?status=${k}`}>
                {label(STATUS_LABEL, k)} {n}
              </Link>
            ))}
          </p>
          {jb.data.rows.length === 0 ? (
            <Empty>No jobs.</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="jobs-table">
                <thead>
                  <tr>
                    <th>Job</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Attempts</th>
                    <th>Run after</th>
                    <th>Last error</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {jb.data.rows.map((j) => (
                    <tr key={j.job_id}>
                      <td>{j.job_id}</td>
                      <td>{j.job_type}</td>
                      <td>{label(STATUS_LABEL, j.status)}</td>
                      <td>
                        {j.attempts}/{j.max_attempts}
                      </td>
                      <td>{etDateTime(j.run_after)}</td>
                      <td className="muted">{j.last_error ?? ""}</td>
                      <td>{admin && j.status === "dead" && <PostButton url={`/api/ops/jobs/${j.job_id}/requeue`} label="Requeue" testId={`requeue-${j.job_id}`} />}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </main>
  );
}
