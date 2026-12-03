import Link from "next/link";
import { notFound } from "next/navigation";

import { attempt, Empty, Failed } from "@/components/States";
import { StepBar } from "@/components/StepBar";
import { SubmissionPanel } from "@/components/SubmissionPanel";
import { BUCKETS, CATEGORIES, CATEGORY_LABEL, CHANNEL_LABEL, CHANNELS, DISPOSITION_LABEL, matrixOf, type CollectionQuery } from "@/lib/collection";
import { etDateTime, etSeconds, label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";
import { stepData } from "@/lib/steps";

export const dynamic = "force-dynamic";

const FILTER_KEYS = ["channel", "category", "disposition", "q"] as const;

function href(ticker: string, f: CollectionQuery, extra: Record<string, string | undefined> = {}): string {
  const p = new URLSearchParams();
  for (const k of FILTER_KEYS) if (f[k]) p.set(k, f[k]!);
  for (const [k, v] of Object.entries(extra)) if (v) p.set(k, v);
  const s = p.toString();
  return `/stock/${ticker}/collection${s ? `?${s}` : ""}`;
}

// ① Collection (DP 2.26; D-45; AC-58): what this run retrieved — channel x category matrix from collection_runs.counts,
// filters, and the full item list (kept, duplicate, excluded, pending, failed) with reasons and the four times.
export default async function Collection({ params, searchParams }: { params: Promise<{ ticker: string }>; searchParams: SearchParams }) {
  const { ticker } = await params;
  const sp = await searchParams;
  const { db, viewer } = await pageContext(searchParams);
  const sr = await attempt(() => db.security(ticker));
  if (!sr.ok) return <Failed error={sr.error} retry={`/stock/${ticker}/collection`} />;
  const s = sr.data;
  if (!s) notFound();
  const f: CollectionQuery = {};
  for (const k of FILTER_KEYS) {
    const v = first(sp[k])?.trim();
    if (v) f[k] = v.slice(0, 100);
  }
  const focus = first(sp.item);
  const [d, subs] = await Promise.all([stepData(db, viewer, s), db.submissions(s.security_id).catch(() => [])]);
  const head = (
    <>
      <h1>
        {s.ticker} <small className="muted">
          ① Collection <span className="zh" lang="zh-CN">信息采集</span>
        </small>
      </h1>
      <StepBar ticker={s.ticker} active="collection" d={d} />
      <SubmissionPanel securityId={s.security_id} ticker={s.ticker} initial={subs} />
    </>
  );
  if (!d.canSeeCollection)
    return (
      <main>
        {head}
        <Empty>Collection items are visible to researchers and above only.</Empty>
      </main>
    );
  const cr = await attempt(() => db.collection(s.security_id, { ...f, cursor: first(sp.cursor), focus }));
  if (!cr.ok)
    return (
      <main>
        {head}
        <Failed error={cr.error} retry={`/stock/${ticker}/collection`} />
      </main>
    );
  const v = cr.data;
  if (!v)
    return (
      <main>
        {head}
        <Empty>No collection record for this company yet.</Empty>
      </main>
    );
  const counts = v.run.counts as Record<string, number>;
  const raw = v.run.counts as Record<string, unknown>;
  const byChannel = (raw.by_channel ?? {}) as Record<string, number>;
  const byCategory = (raw.by_category ?? {}) as Record<string, number>;
  const matrix = matrixOf(raw);
  const chans = CHANNELS.filter((c) => byChannel[c]);
  const cats = CATEGORIES.filter((c) => byCategory[c]);
  const shownFilters = focus && v.focus_found ? {} : f;
  return (
    <main>
      {head}
      <section className="card">
        <dl className="kv">
          <dt>Collection run</dt>
          <dd>
            <code>{v.run.collection_run_id}</code>
          </dd>
          <dt>Search window</dt>
          <dd>
            {etDateTime(v.run.window_from)} → {etDateTime(v.run.window_to)} (by available time)
          </dd>
          <dt>Sources</dt>
          <dd>
            {v.run.sources_polled.map((p) => (
              <span key={`${p.source_id}-${p.channel}`} className={`badge ${p.status === "ok" ? "" : "warn"}`} style={{ marginRight: 4 }}>
                {label(CHANNEL_LABEL, p.channel)} {p.items_fetched}
                {p.status !== "ok" ? ` · ${p.status}` : ""}
              </span>
            ))}
          </dd>
        </dl>
      </section>

      <h2>Disposition</h2>
      <p className="filters" data-testid="buckets">
        <Link href={href(s.ticker, {})} className="badge" data-testid="bucket-all">
          All {counts.fetched ?? 0}
        </Link>
        {BUCKETS.map((b) => (
          <Link key={b.key} href={href(s.ticker, { disposition: b.filter })} className="badge" data-testid={`bucket-${b.key}`}>
            {b.label} {counts[b.key] ?? 0}
          </Link>
        ))}
      </p>

      <h2>Channel × category</h2>
      <div className="table-wrap">
        <table className="matrix" data-testid="matrix">
          <thead>
            <tr>
              <th scope="col">Channel \ category</th>
              {cats.map((c) => (
                <th key={c} scope="col" className="num">
                  {label(CATEGORY_LABEL, c)}
                </th>
              ))}
              <th scope="col" className="num">
                Total
              </th>
            </tr>
          </thead>
          <tbody>
            {chans.map((ch) => (
              <tr key={ch}>
                <th scope="row">{label(CHANNEL_LABEL, ch)}</th>
                {cats.map((c) => {
                  const n = matrix[ch]?.[c] ?? 0;
                  return (
                    <td key={c} className="num">
                      {n ? (
                        <Link href={href(s.ticker, { channel: ch, category: c })} data-testid={`cell-${ch}-${c}`} aria-label={`${label(CHANNEL_LABEL, ch)} · ${label(CATEGORY_LABEL, c)}: ${n} items`}>
                          {n}
                        </Link>
                      ) : (
                        <span className="muted">·</span>
                      )}
                    </td>
                  );
                })}
                <td className="num">
                  <Link href={href(s.ticker, { channel: ch })} data-testid={`row-total-${ch}`}>
                    {byChannel[ch]}
                  </Link>
                </td>
              </tr>
            ))}
            <tr>
              <th scope="row">Total</th>
              {cats.map((c) => (
                <td key={c} className="num">
                  <Link href={href(s.ticker, { category: c })} data-testid={`col-total-${c}`}>
                    {byCategory[c]}
                  </Link>
                </td>
              ))}
              <td className="num">{counts.fetched ?? 0}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h2>Items</h2>
      <form className="filters" method="get" action={`/stock/${s.ticker}/collection`} data-testid="filters">
        <label>
          Channel
          <select name="channel" defaultValue={shownFilters.channel ?? ""}>
            <option value="">All</option>
            {CHANNELS.map((c) => (
              <option key={c} value={c}>
                {label(CHANNEL_LABEL, c)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Category
          <select name="category" defaultValue={shownFilters.category ?? ""}>
            <option value="">All</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {label(CATEGORY_LABEL, c)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Disposition
          <select name="disposition" defaultValue={shownFilters.disposition ?? ""}>
            <option value="">All</option>
            <option value="excluded">Excluded (all)</option>
            {Object.entries(DISPOSITION_LABEL).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Search titles
          <input type="search" name="q" defaultValue={shownFilters.q ?? ""} />
        </label>
        <button type="submit">Filter</button>
        <Link href={href(s.ticker, {})}>Clear</Link>
      </form>
      {focus && !v.focus_found && <p className="error">The cited item {focus} is not in this collection run.</p>}
      <p>
        <strong data-testid="item-total">{v.total}</strong> items
        {v.total > 0 ? `, showing ${v.offset + 1}–${v.offset + v.items.length}` : ""}
        {focus && v.focus_found ? " (jumped to the cited item; filters cleared)" : ""}
      </p>
      {v.items.length === 0 ? (
        <Empty>No items match these filters.</Empty>
      ) : (
        <ul className="items" data-testid="items">
          {v.items.map((i) => {
            const restricted = i.disposition === "excluded_restricted";
            return (
              <li
                key={i.item_id}
                id={`item-${i.item_id}`}
                data-testid={`item-${i.item_id}`}
                className={`${restricted ? "restricted" : ""}${i.item_id === focus ? " focus" : ""}`}
                aria-current={i.item_id === focus ? "true" : undefined}
              >
                <div>
                  <span className={`badge ${i.disposition === "kept" ? "ok" : i.disposition === "fetch_failed" ? "bad" : i.disposition === "pending_review" ? "warn" : ""}`}>
                    {label(DISPOSITION_LABEL, i.disposition)}
                  </span>{" "}
                  <span className="badge">{label(CHANNEL_LABEL, i.channel)}</span> <span className="badge">{label(CATEGORY_LABEL, i.category)}</span>{" "}
                  <span data-testid="item-title">{i.title}</span>
                </div>
                {!restricted && i.snippet && <div className="muted">{i.snippet}</div>}
                {(i.exclusion_reason || i.duplicate_of) && (
                  <div className="muted">
                    {i.exclusion_reason ? `Reason: ${i.exclusion_reason}` : ""}
                    {i.duplicate_of && (
                      <>
                        Duplicate of <Link href={href(s.ticker, {}, { item: i.duplicate_of }) + `#item-${i.duplicate_of}`}>{i.duplicate_of}</Link>
                      </>
                    )}
                  </div>
                )}
                {!restricted && (
                  <div className="times">
                    Occurred {etSeconds(i.occurred_at)} · Source published {etSeconds(i.source_published_at)} · Received {etSeconds(i.received_at)} · Available {etSeconds(i.available_at)}
                    {i.linked_evidence_ids.length > 0 ? ` · Evidence ${i.linked_evidence_ids.join(", ")}` : ""}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <nav className="pager" aria-label="Pagination">
        {v.prev_cursor !== null ? (
          <Link href={href(s.ticker, shownFilters, { cursor: v.prev_cursor })} data-testid="page-prev">
            ← Previous
          </Link>
        ) : (
          <span className="muted">← Previous</span>
        )}
        {v.next_cursor !== null ? (
          <Link href={href(s.ticker, shownFilters, { cursor: v.next_cursor })} data-testid="page-next">
            Next →
          </Link>
        ) : (
          <span className="muted">Next →</span>
        )}
      </nav>
    </main>
  );
}
