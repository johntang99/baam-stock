import Link from "next/link";
import type { ModelVersions } from "contracts";

import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { LAYERS_LABEL, MODEL_STATUS_LABEL } from "@/lib/data/admin-types";
import { denied } from "@/lib/admin-page";
import { label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

interface Summary {
  n_features?: number;
  classes?: Record<string, { feature: string; coef: number }[]>;
  offsets?: Record<string, Record<string, number>>;
}

const STATUS_CLASS: Record<string, string> = { live: "ok", shadow: "warn", pending_approval: "warn", rejected: "bad", rolled_back: "bad" };

function Side({ m }: { m: ModelVersions | undefined }) {
  if (!m) return <p className="muted">—</p>;
  const s = (m.param_summary ?? {}) as Summary;
  return (
    <div data-testid={`params-${m.model_version_id}`}>
      <p>
        <strong>{m.model_version_id}</strong>
        <br />
        {m.model_family} · {label(LAYERS_LABEL, m.param_layers)} · <span className={`badge ${STATUS_CLASS[m.status] ?? ""}`}>{label(MODEL_STATUS_LABEL, m.status)}</span>
      </p>
      <p className="muted">
        {s.n_features ?? m.features?.length ?? 0} features · calibration {m.calibration_version ?? "—"} · hyperparams {JSON.stringify(m.hyperparams ?? {})}
      </p>
      {Object.entries(s.classes ?? {}).map(([c, xs]) => (
        <p key={c}>
          <span className="badge">{c}</span> {xs.map((x) => `${x.feature} ${x.coef > 0 ? "+" : ""}${x.coef}`).join(" · ")}
        </p>
      ))}
      {Object.keys(s.offsets ?? {}).length > 0 && (
        <>
          <h4>Sector / company offsets (logit, shrunk)</h4>
          <ul data-testid="offsets">
            {Object.entries(s.offsets ?? {}).map(([g, v]) => (
              <li key={g}>
                {g}: {Object.entries(v).map(([c, x]) => `${c} ${x > 0 ? "+" : ""}${x}`).join(" · ")}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

// Parameter diff: live vs candidate (market / sector / company layers)(DC §6 GET /api/admin/models/{id}/compare/{other})
export default async function Models({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  const no = denied(viewer, "/admin/models");
  if (no) return no;
  const r = await attempt(() => db.modelVersions());
  if (!r.ok) return <Failed error={r.error} retry="/admin/models" />;
  const ms = r.data;
  const live = ms.find((m) => m.status === "live" && m.target_id === "regular_60m");
  const a = ms.find((m) => m.model_version_id === first(sp.a)) ?? live ?? ms[0];
  const b = ms.find((m) => m.model_version_id === first(sp.b)) ?? ms.find((m) => m !== a && m.target_id === a?.target_id && ["shadow", "candidate", "pending_approval"].includes(m.status));
  return (
    <main>
      <h1>Parameter diff <span className="zh" lang="zh-CN">参数对比</span></h1>
      <AdminNav current="/admin/models" />
      {ms.length === 0 ? (
        <Empty>No registered models yet.</Empty>
      ) : (
        <>
          <div className="compare" data-testid="model-compare">
            <div>
              <h3>A</h3>
              <Side m={a} />
            </div>
            <div>
              <h3>B</h3>
              <Side m={b} />
            </div>
          </div>
          <h2>All models</h2>
          <div className="table-wrap">
            <table data-testid="models-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Target</th>
                  <th>Family</th>
                  <th>Layers</th>
                  <th>Status</th>
                  <th>Compare</th>
                </tr>
              </thead>
              <tbody>
                {ms.map((m) => (
                  <tr key={m.model_version_id}>
                    <td>{m.model_version_id}</td>
                    <td>{m.target_id}</td>
                    <td>{m.model_family}</td>
                    <td>{label(LAYERS_LABEL, m.param_layers)}</td>
                    <td>
                      <span className={`badge ${STATUS_CLASS[m.status] ?? ""}`}>{label(MODEL_STATUS_LABEL, m.status)}</span>
                    </td>
                    <td>
                      <Link href={`/admin/models?a=${a?.model_version_id ?? ""}&b=${m.model_version_id}`}>Set as B</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </main>
  );
}
