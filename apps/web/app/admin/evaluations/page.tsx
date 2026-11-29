import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { GATE_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { etDateTime, label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// 验证列表 (GET /api/admin/evaluations?candidate=)
export default async function Evaluations({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  const no = denied(viewer, "/admin/evaluations");
  if (no) return no;
  const r = await attempt(() => db.evaluations(first(sp.candidate)));
  return (
    <main>
      <h1>验证总览</h1>
      <AdminNav current="/admin/evaluations" />
      {!r.ok ? (
        <Failed error={r.error} retry="/admin/evaluations" />
      ) : r.data.length === 0 ? (
        <Empty>还没有评估。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="evaluations-table">
            <thead>
              <tr>
                <th>评估</th>
                <th>候选</th>
                <th>对照</th>
                <th>样本</th>
                <th>共同样本</th>
                <th>门槛</th>
                <th>时间</th>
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
