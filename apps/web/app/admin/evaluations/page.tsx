import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { GATE_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Evaluations list (GET /api/admin/evaluations?candidate=)
export default async function Evaluations({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  const no = denied(viewer, "/admin/evaluations");
  if (no) return no;
  const r = await attempt(() => db.evaluations(first(sp.candidate)));
  return (
    <main>
      <h1>Validation overview <span className="zh" lang="zh-CN">验证总览</span></h1>
      <AdminNav current="/admin/evaluations" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/evaluations" />
      ) : r.data.length === 0 ? (
        <Empty>No evaluations yet.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="evaluations-table">
            <thead>
              <tr>
                <th>Evaluation</th>
                <th>Candidate</th>
                <th>Comparator</th>
                <th>Samples</th>
                <th>Common samples</th>
                <th>Gate</th>
                <th>Time</th>
              </tr>
            </thead>
            <tbody>
              {r.data.map((e) => (
                <tr key={e.evaluation_id}>
                  <td>
                    <Link href={`/admin/evaluations/${e.evaluation_id}`}>{e.evaluation_id}</Link>
                  </td>
                  <td>{e.candidate_model_version_id}</td>
                  <td>{e.comparator_model_version_id}</td>
                  <td>{e.eval_subset}</td>
                  <td className="num">{e.common_coverage.n_common}</td>
                  <td>
                    <span className={`badge ${e.gate_result === "pass" ? "ok" : e.gate_result === "fail" ? "bad" : "warn"}`}>{label(GATE_LABEL, e.gate_result)}</span>
                  </td>
                  <td>{etDateTime(e.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
