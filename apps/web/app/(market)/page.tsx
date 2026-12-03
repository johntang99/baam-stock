import Link from "next/link";

import { QualityBadge } from "@/components/QualityBadge";
import { RefreshButton } from "@/components/RefreshButton";
import { Sparkline } from "@/components/Sparkline";
import { attempt, Empty, Failed } from "@/components/States";
import { ExpiredBadge } from "@/components/Validity";
import type { DataSource, SecuritySummary } from "@/lib/data/types";
import { CLASS_LABEL, etDateTime, etTime, label, pct, pp, STATUS_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";
import { type LastClose, sectorView } from "@/lib/relative";

export const dynamic = "force-dynamic";

const LOOKBACK = 30; // sessions in the sparkline
const MARKET_STATE: Record<string, string> = { pre_market: "Pre-market", regular: "Regular", post_market: "After hours", closed: "Closed", halted: "Halted" };
const EXPL: Record<string, [string, string]> = { supported: ["Supported", "ok"], partial: ["Partly explained", "warn"], insufficient: ["Insufficient evidence", "bad"] };
const STATUS_CLS: Record<string, string> = { settled: "ok", published: "", awaiting_settlement: "warn", abstained: "warn", unsettleable: "bad" };
const LEGEND = ["published", "awaiting_settlement", "settled", "abstained", "unsettleable"];

interface Daily {
  values: number[];
  last: LastClose;
}

/** Last official close, its move vs the peer basket and the last LOOKBACK sessions (total return), per security. */
async function dailyFor(db: DataSource, secs: SecuritySummary[]): Promise<Map<string, Daily>> {
  const benches = await Promise.all(
    secs.map((s) => db.benchmark(s.snapshot?.benchmark_version_id ?? `bmv_semis_peer_ex_${s.ticker.toLowerCase()}_v1`).catch(() => null)),
  );
  const ids = new Set(secs.map((s) => s.security_id));
  for (const b of benches) for (const c of b?.constituents ?? []) ids.add(c.security_id);
  const from = new Date(Date.now() - 70 * 86_400_000).toISOString().slice(0, 10);
  const bars = await db.dailyBars([...ids], from);
  const out = new Map<string, Daily>();
  secs.forEach((s, i) => {
    const b = benches[i];
    if (!b) return;
    const v = sectorView(s.security_id, bars, Object.fromEntries(b.constituents.map((c) => [c.security_id, c.weight])), null, Date.now(), LOOKBACK);
    if (v) out.set(s.security_id, { values: v.points.map((p) => p.stock_pct), last: v.last });
  });
  return out;
}

// Monitoring page (DP 2.07, 2.22; DC §6 GET /api/securities; prototype "company monitor"): one card per covered
// security with the latest snapshot (move, vs basket, explanation, catalyst, data quality, expiry), the last official
// close with a 30-session trend from daily bars, and the latest 60-minute and next-day forecast status.
export default async function Monitor({ searchParams }: { searchParams: SearchParams }) {
  const { db } = await pageContext(searchParams);
  const r = await attempt(() => db.listSecurities());
  const secs = r.ok ? r.data : [];
  const [daily, preds] = await Promise.all([
    dailyFor(db, secs).catch(() => new Map<string, Daily>()),
    db.predictions({ limit: 300 }).catch(() => []),
  ]);
  const newest = [...preds].sort((a, b) => String(b.published_at ?? "").localeCompare(String(a.published_at ?? "")));
  const latest = (sec: string, row: string) => newest.find((p) => p.security_id === sec && p.target_row_id === row) ?? null;
  return (
    <main>
      <div className="pagehead">
        <div>
          <h1>
            Monitor <span className="zh" lang="zh-CN">监控</span>
          </h1>
          <div className="muted small">
            AI semiconductors · peer basket <code>semis_peer_v1</code> (equal weight, target excluded) · SOXX for reference only
          </div>
        </div>
      </div>
      {!r.ok ? (
        <Failed error={r.error} retry="/" />
      ) : r.data.length === 0 ? (
        <Empty>No security snapshots to show yet. Snapshots are generated every 5 minutes during market hours.</Empty>
      ) : (
        <div className="cards g4" data-testid="monitor-grid">
          {r.data.map((s) => {
            const sn = s.snapshot;
            const day = sn?.day_return_pct ?? null;
            const d = daily.get(s.security_id);
            const p60 = latest(s.security_id, "tgt_regular_60m_v1");
            const p1d = latest(s.security_id, "tgt_close_1d_v1");
            const [ex, exCls] = sn ? (EXPL[sn.explanation_status] ?? [sn.explanation_status, ""]) : ["", ""];
            const call = (p: typeof p60) => {
              if (!p) return "—";
              const probs = (p.probabilities ?? null) as Record<string, number> | null;
              return p.predicted_class ? `${label(CLASS_LABEL, p.predicted_class)}${probs?.[p.predicted_class] != null ? ` ${Math.round(probs[p.predicted_class] * 100)}%` : ""}` : label(STATUS_LABEL, p.status);
            };
            return (
              <article className="card" key={s.security_id} data-testid={`card-${s.ticker}`}>
                <div className="mrow">
                  <h3 style={{ margin: 0 }}>
                    <Link href={`/stock/${s.ticker}`}>{s.ticker}</Link> <small className="muted">{s.legal_name}</small>
                  </h3>
                  {sn && <span className="badge">{label(MARKET_STATE, sn.market_state)}</span>}
                </div>
                {d && (
                  <div data-testid="last-close">
                    <div className="mrow">
                      <span className="price num">{d.last.close.toFixed(2)}</span>
                      <span className={`num ${(d.last.day_pct ?? 0) > 0 ? "up" : (d.last.day_pct ?? 0) < 0 ? "down" : ""}`}>{pct(d.last.day_pct)}</span>
                    </div>
                    <div className="small muted">
                      Official close {etDateTime(d.last.official_close_ts)} · vs basket {pp(d.last.rel_day_pp)}
                    </div>
                    <Sparkline values={d.values} label={`${s.ticker} total return over the last ${d.values.length} sessions: ${pct(d.values.at(-1) ?? null)}`} />
                  </div>
                )}
                {sn ? (
                  <>
                    <div className="small" data-testid="snapshot-line">
                      <span className="muted">Snapshot {etTime(sn.analysis_as_of)} · </span>
                      <b className={day !== null && day > 0 ? "up" : day !== null && day < 0 ? "down" : ""}>{pct(day)}</b>
                      <span className="muted"> · vs basket {pp(sn.day_relative_pp ?? null)}</span>
                    </div>
                    <p className="muted small" style={{ margin: "0.3rem 0" }}>
                      {sn.explanation_summary}
                    </p>
                    <div className="row small">
                      <span className={`badge ${exCls}`}>{ex}</span>
                      <span className={`badge ${sn.new_catalyst_found ? "warn" : ""}`}>{sn.new_catalyst_found ? "New catalyst" : "No new catalyst"}</span>
                    </div>
                  </>
                ) : (
                  <p className="muted">No snapshot yet</p>
                )}
                <dl className="kv small" data-testid="forecast-status">
                  <dt>60-min</dt>
                  <dd>
                    {p60 ? (
                      <Link href={`/predictions/${p60.prediction_id}`}>
                        <span className={`badge ${STATUS_CLS[p60.status] ?? ""}`}>{label(STATUS_LABEL, p60.status)}</span> {p60.predicted_class ? call(p60) : ""}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </dd>
                  <dt>Next day</dt>
                  <dd>{p1d ? <Link href={`/predictions/${p1d.prediction_id}`}>{call(p1d)}</Link> : "—"}</dd>
                </dl>
                {sn && (
                  <div className="row">
                    <QualityBadge quality={sn.data_quality} lastValidAt={sn.last_valid_at} />
                    {s.snapshot_expired && <ExpiredBadge validUntil={sn.valid_until} />}
                    <RefreshButton securityId={s.security_id} />
                  </div>
                )}
                <div className="small">
                  <Link href={`/stock/${s.ticker}#predictions`}>Forecasts</Link> · <Link href={`/stock/${s.ticker}`}>Stock page</Link>
                </div>
              </article>
            );
          })}
        </div>
      )}
      <section className="card" style={{ marginTop: "0.8rem" }} data-testid="status-legend">
        <h2>Forecast status</h2>
        <div className="row small">
          {LEGEND.map((k) => (
            <span key={k} className={`badge ${STATUS_CLS[k] ?? ""}`}>
              {label(STATUS_LABEL, k)}
            </span>
          ))}
        </div>
        <p className="small muted">
          Prices are official closes from daily bars; live intraday quotes are not connected yet. Forecasts marked internal shadow are not shown to users and are not trade signals.
        </p>
      </section>
    </main>
  );
}
