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
      <h1>任务与告警</h1>
      <h2>
        告警 <small className="muted">{showAll ? <Link href="/ops/jobs">只看未关闭</Link> : <Link href="/ops/jobs?alerts=all">看全部</Link>}</small>
      </h2>
      {!al.ok ? (
        <Failed error={al.error} retry="/ops/jobs" />
      ) : al.data.length === 0 ? (
        <Empty>没有未关闭的告警。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="alerts-table">
            <thead>
              <tr>
                <th>级别</th>
                <th>类型</th>
                <th>对象</th>
                <th>开始</th>
                <th>内容</th>
                <th>确认</th>
                <th>关闭</th>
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
                        <PostButton url={`/api/ops/alerts/${a.alert_id}/ack`} label="确认" testId={`ack-${a.alert_id}`} />
                      )}
                    </td>
                    <td>{a.resolved_at ? etDateTime(a.resolved_at) : "未关闭"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <h2>任务队列</h2>
      {!jb.ok ? (
        <Failed error={jb.error} retry="/ops/jobs" />
      ) : (
        <>
          <p className="row" data-testid="job-counts">
            <Link href="/ops/jobs">全部</Link>
            {Object.entries(jb.data.counts).map(([k, n]) => (
              <Link key={k} href={`/ops/jobs?status=${k}`}>
                {label(STATUS_LABEL, k)} {n}
              </Link>
            ))}
          </p>
          {jb.data.rows.length === 0 ? (
            <Empty>没有任务。</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="jobs-table">
                <thead>
                  <tr>
                    <th>任务</th>
                    <th>类型</th>
                    <th>状态</th>
                    <th>尝试</th>
                    <th>计划时间</th>
                    <th>最后错误</th>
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
                      <td>{admin && j.status === "dead" && <PostButton url={`/api/ops/jobs/${j.job_id}/requeue`} label="重新入队" testId={`requeue-${j.job_id}`} />}</td>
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
