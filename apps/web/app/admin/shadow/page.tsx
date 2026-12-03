import Link from "next/link";

import { ActionForm } from "@/components/AdminActions";
import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { GATE_LABEL, LAYERS_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { label } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Shadow tests (DP 3.05): models forecasting next to the live one at every slot. Progress counts settled shadow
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
      <h1>Shadow tests <span className="zh" lang="zh-CN">影子测试</span></h1>
      <AdminNav current="/admin/shadow" />
      <p className="muted">Shadow forecasts are published alongside live ones at the same time and window, visible to researchers only and excluded from the main score; they count toward scoring only after the window ends and settles.</p>
      {r.data.rows.length === 0 ? (
        <Empty>No models in shadow test.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="shadow-table">
            <thead>
              <tr>
                <th>Model</th>
                <th>Layers</th>
                <th>Settled shadow trading days</th>
                <th>Latest evaluation</th>
              </tr>
            </thead>
            <tbody>
              {r.data.rows.map((s) => (
                <tr key={s.model.model_version_id} data-testid={`shadow-${s.model.model_version_id}`}>
                  <td>{s.model.model_version_id}</td>
                  <td>{label(LAYERS_LABEL, s.model.param_layers)}</td>
                  <td>
                    <progress max={s.needed} value={Math.min(s.sessions, s.needed)} aria-label="Shadow trading days progress" /> {s.sessions} / {s.needed}
                    {s.sessions >= s.needed ? <span className="badge ok">Complete</span> : <span className="badge warn">Not complete; cannot submit for approval</span>}
                  </td>
                  <td>
                    {s.latest ? (
                      <Link href={`/admin/evaluations/${s.latest.evaluation_id}`}>{label(GATE_LABEL, s.latest.gate_result)}</Link>
                    ) : (
                      <span className="muted">None yet (scored automatically after each trading day closes)</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Candidate models</h2>
      {candidates.length === 0 ? (
        <Empty>No candidate models.</Empty>
      ) : (
        <ul data-testid="candidates">
          {candidates.map((m) => (
            <li key={m.model_version_id}>
              {m.model_version_id} · {m.model_family} · {label(LAYERS_LABEL, m.param_layers)}{" "}
              <ActionForm url={`/api/admin/models/${m.model_version_id}/shadow`} label="Enter shadow test" testId={`enter-shadow-${m.model_version_id}`} />
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
