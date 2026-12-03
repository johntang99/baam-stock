import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const KINDS: [string, string][] = [
  ["added", "Added"],
  ["removed", "Removed"],
  ["corrected", "Corrected"],
  ["filtered", "Newly filtered"],
  ["unfiltered", "Unfiltered"],
  ["unchanged", "Unchanged"],
];

// Dataset diff (DP 3.01; GET /api/admin/datasets/{a}/diff/{b}): ?vs=<base> (default: the parent version)
export default async function DatasetCompare({ params, searchParams }: { params: Promise<{ dataset_version_id: string }>; searchParams: SearchParams }) {
  const { dataset_version_id } = await params;
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  const no = denied(viewer, `/admin/datasets/${dataset_version_id}`);
  if (no) return no;
  const r = await attempt(() => db.datasetCompare(dataset_version_id, first(sp.vs)));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/datasets/${dataset_version_id}`} />;
  if (!r.data) return <Empty>No such dataset version.</Empty>;
  const { dataset: d, base: b, diff } = r.data;
  const meta: [string, (x: typeof d) => string][] = [
    ["Time range", (x) => `${(x.time_range as { start: string }).start} → ${(x.time_range as { end: string }).end}`],
    ["Rows", (x) => x.n_rows.toLocaleString()],
    ["Trading days", (x) => String(x.n_trading_days)],
    ["Event clusters", (x) => String(x.n_event_clusters)],
    ["Class balance", (x) => Object.entries(x.class_balance as Record<string, number>).map(([k, v]) => `${k} ${(v * 100).toFixed(0)}%`).join(" · ")],
    ["Exclusions", (x) => Object.entries(x.exclusions as Record<string, number>).map(([k, v]) => `${k} ${v}`).join(" · ")],
    ["Feature set version", (x) => x.feature_set_version],
  ];
  return (
    <main>
      <h1>Dataset diff <span className="zh" lang="zh-CN">数据快照对比</span></h1>
      <AdminNav current="/admin/datasets" />
      <p>
        {b ? b.dataset_version_id : "—"} → <strong>{d.dataset_version_id}</strong>
      </p>
      <div className="table-wrap">
        <table data-testid="dataset-meta">
          <thead>
            <tr>
              <th />
              <th>Base</th>
              <th>This version</th>
            </tr>
          </thead>
          <tbody>
            {meta.map(([k, f]) => (
              <tr key={k}>
                <td>{k}</td>
                <td>{b ? f(b) : "—"}</td>
                <td>{f(d)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h2>Row-level diff</h2>
      {!b ? (
        <Empty>This is the first version; there is no previous version to compare.</Empty>
      ) : !diff ? (
        <Empty>
          Row-level diff not computed yet. Run <code>uv run sr dataset-diff {b.dataset_version_id} {d.dataset_version_id}</code>.
        </Empty>
      ) : (
        <>
          <div className="row" data-testid="diff-counts">
            {KINDS.map(([k, cn]) => (
              <span key={k} className="badge" data-testid={`diff-${k}`}>
                {cn} {(diff.counts as Record<string, number>)[k].toLocaleString()}
              </span>
            ))}
          </div>
          <h3>By exclusion reason</h3>
          <div className="table-wrap">
            <table data-testid="diff-reasons">
              <thead>
                <tr>
                  <th>Reason</th>
                  <th>Base</th>
                  <th>This version</th>
                  <th>Newly filtered</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(diff.by_reason as Record<string, { base: number; new: number; newly_filtered: number }>).map(([k, v]) => (
                  <tr key={k}>
                    <td>{k}</td>
                    <td className="num">{v.base}</td>
                    <td className="num">{v.new}</td>
                    <td className="num">{v.newly_filtered}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {Object.keys(diff.split_changes).length > 0 && (
            <>
              <h3>Split changes</h3>
              <ul data-testid="diff-splits">
                {Object.entries(diff.split_changes as Record<string, { from: string; to: string }>).map(([k, v]) => (
                  <li key={k}>
                    {k}: {v.from} → {v.to}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3>Samples (up to 50)</h3>
          <ul data-testid="diff-samples">
            {(diff.samples as { kind: string; security_id: string; sample_ts: string; fields?: string[]; reason?: string }[]).map((s, i) => (
              <li key={i}>
                <span className="badge">{KINDS.find(([k]) => k === s.kind)?.[1] ?? s.kind}</span> {s.security_id} · {s.sample_ts}
                {s.fields && <span className="muted"> · {s.fields.join(", ")}</span>}
                {s.reason && <span className="muted"> · {s.reason}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
