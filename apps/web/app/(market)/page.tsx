import Link from "next/link";

import { QualityBadge } from "@/components/QualityBadge";
import { RefreshButton } from "@/components/RefreshButton";
import { ExpiredBadge } from "@/components/Validity";
import { attempt, Empty, Failed } from "@/components/States";
import { etTime, pct, pp } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Monitoring page (DP 2.07, 2.22; DC §6 GET /api/securities): one card per covered security, latest snapshot,
// its data quality (stale -> last valid time) and whether it is past valid_until (AC-49).
export default async function Monitor({ searchParams }: { searchParams: SearchParams }) {
  const { db } = await pageContext(searchParams);
  const r = await attempt(() => db.listSecurities());
  return (
    <main>
      <h1>
        Monitor <span className="zh" lang="zh-CN">监控</span>
      </h1>
      {!r.ok ? (
        <Failed error={r.error} retry="/" />
      ) : r.data.length === 0 ? (
        <Empty>No security snapshots to show yet. Snapshots are generated every 5 minutes during market hours.</Empty>
      ) : (
        <div className="grid" data-testid="monitor-grid">
          {r.data.map((s) => {
            const sn = s.snapshot;
            const day = sn?.day_return_pct ?? null;
            return (
              <article className="card" key={s.security_id} data-testid={`card-${s.ticker}`}>
                <h3>
                  <Link href={`/stock/${s.ticker}`}>{s.ticker}</Link>
                  <small className="muted">{s.legal_name}</small>
                </h3>
                {sn ? (
                  <>
                    <div className="row">
                      <span className={`num ${day !== null && day > 0 ? "up" : day !== null && day < 0 ? "down" : ""}`}>{pct(day)}</span>
                      <span className="muted">vs basket {pp(sn.day_relative_pp ?? null)}</span>
                    </div>
                    <p className="muted" style={{ margin: "0.3rem 0" }}>
                      {sn.explanation_summary}
                    </p>
                    <div className="row">
                      <QualityBadge quality={sn.data_quality} lastValidAt={sn.last_valid_at} />
                      {s.snapshot_expired && <ExpiredBadge validUntil={sn.valid_until} />}
                      <small className="muted">Snapshot {etTime(sn.analysis_as_of)}</small>
                      <RefreshButton securityId={s.security_id} />
                    </div>
                  </>
                ) : (
                  <p className="muted">No snapshot yet</p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </main>
  );
}
