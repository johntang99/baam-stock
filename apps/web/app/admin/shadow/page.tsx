import Link from "next/link";

import { ActionForm } from "@/components/AdminActions";
import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { GATE_LABEL, LAYERS_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// 影子测试 (DP 3.05): models forecasting next to the live one at every slot. Progress counts settled shadow
// sessions only — a forecast whose window has not ended is not scored (AC-20). Candidates can be put into shadow.
export default async function Shadow({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/shadow");
  if (no) return no;
  const r = await attempt(async () => ({ rows: await db.shadowBoard(), models: await db.modelVersions() }));
  if (!r.ok) return <Failed error={r.error} retry="/admin/shadow" />;
  const candidates = r.data.models.filter((m) => m.status === "candidate" && !["class_frequency", "har_vol"].includes(m.model_family));
  return (
    <main>
      <h1>影子测试</h1>
      <AdminNav current="/admin/shadow" />
      <p className="muted">影子预测与线上预测同一时点、同一窗口并行发布，只对研究员可见、不进主评分；窗口结束并结算后才计入评分。</p>
      {r.data.rows.length === 0 ? (
        <Empty>没有处于影子测试的模型。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="shadow-table">
            <thead>
              <tr>
                <th>模型</th>
                <th>参数层</th>
                <th>已结算影子交易日</th>
                <th>最近评估</th>
              </tr>
            </thead>
            <tbody>
              {r.data.rows.map((s) => (
                <tr key={s.model.model_version_id} data-testid={`shadow-${s.model.model_version_id}`}>
                  <td>{s.model.model_version_id}</td>
                  <td>{label(LAYERS_LABEL, s.model.param_layers)}</td>
                  <td>
                    <progress max={s.needed} value={Math.min(s.sessions, s.needed)} aria-label="影子交易日进度" /> {s.sessions} / {s.needed}
                    {s.sessions >= s.needed ? <span className="badge ok">已满</span> : <span className="badge warn">未满，不能提交审批</span>}
                  </td>
                  <td>
                    {s.latest ? (
                      <Link href={`/admin/evaluations/${s.latest.evaluation_id}`}>{label(GATE_LABEL, s.latest.gate_result)}</Link>
                    ) : (
                      <span className="muted">尚无（每个交易日收盘后自动评分）</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>候选模型</h2>
      {candidates.length === 0 ? (
        <Empty>没有候选模型。</Empty>
      ) : (
        <ul data-testid="candidates">
          {candidates.map((m) => (
            <li key={m.model_version_id}>
              {m.model_version_id} · {m.model_family} · {label(LAYERS_LABEL, m.param_layers)}{" "}
              <ActionForm url={`/api/admin/models/${m.model_version_id}/shadow`} label="进入影子测试" testId={`enter-shadow-${m.model_version_id}`} />
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
