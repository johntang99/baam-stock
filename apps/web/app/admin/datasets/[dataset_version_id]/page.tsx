import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const KINDS: [string, string][] = [
  ["added", "新增"],
  ["removed", "删除"],
  ["corrected", "更正"],
  ["filtered", "新过滤"],
  ["unfiltered", "取消过滤"],
  ["unchanged", "未变"],
];

// 数据快照对比 (DP 3.01; GET /api/admin/datasets/{a}/diff/{b}): ?vs=<base> (default: the parent version)
export default async function DatasetCompare({ params, searchParams }: { params: Promise<{ dataset_version_id: string }>; searchParams: SearchParams }) {
  const { dataset_version_id } = await params;
  const sp = await searchParams;
  const { db, viewer } = await pageContext(Promise.resolve(sp));
  const no = denied(viewer, `/admin/datasets/${dataset_version_id}`);
  if (no) return no;
  const r = await attempt(() => db.datasetCompare(dataset_version_id, first(sp.vs)));
  if (!r.ok) return <Failed error={r.error} retry={`/admin/datasets/${dataset_version_id}`} />;
  if (!r.data) return <Empty>没有这个数据集版本。</Empty>;
  const { dataset: d, base: b, diff } = r.data;
  const meta: [string, (x: typeof d) => string][] = [
    ["时间范围", (x) => `${(x.time_range as { start: string }).start} → ${(x.time_range as { end: string }).end}`],
    ["行数", (x) => x.n_rows.toLocaleString()],
    ["交易日", (x) => String(x.n_trading_days)],
    ["事件簇", (x) => String(x.n_event_clusters)],
    ["类别分布", (x) => Object.entries(x.class_balance as Record<string, number>).map(([k, v]) => `${k} ${(v * 100).toFixed(0)}%`).join(" · ")],
    ["排除", (x) => Object.entries(x.exclusions as Record<string, number>).map(([k, v]) => `${k} ${v}`).join(" · ")],
    ["特征版本", (x) => x.feature_set_version],
  ];
  return (
    <main>
      <h1>数据快照对比</h1>
      <AdminNav current="/admin/datasets" />
      <p>
        {b ? b.dataset_version_id : "—"} → <strong>{d.dataset_version_id}</strong>
      </p>
      <div className="table-wrap">
        <table data-testid="dataset-meta">
          <thead>
            <tr>
              <th />
              <th>基准版</th>
              <th>本版</th>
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
      <h2>逐行对比</h2>
      {!b ? (
        <Empty>这是首版，没有可对比的上一版。</Empty>
      ) : !diff ? (
        <Empty>
          还没有计算逐行对比。运行 <code>uv run sr dataset-diff {b.dataset_version_id} {d.dataset_version_id}</code>。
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
          <h3>按排除原因</h3>
          <div className="table-wrap">
            <table data-testid="diff-reasons">
              <thead>
                <tr>
                  <th>原因</th>
                  <th>基准版</th>
                  <th>本版</th>
                  <th>本次新过滤</th>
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
              <h3>切分变化</h3>
              <ul data-testid="diff-splits">
                {Object.entries(diff.split_changes as Record<string, { from: string; to: string }>).map(([k, v]) => (
                  <li key={k}>
                    {k}：{v.from} → {v.to}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3>样本（最多 50 条）</h3>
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
