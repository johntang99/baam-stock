import Link from "next/link";
import { notFound } from "next/navigation";

import { ForecastVsActualCard } from "@/components/ForecastVsActualCard";
import { MoveRangeCard } from "@/components/MoveRangeCard";
import { QualityBadge } from "@/components/QualityBadge";
import { RunButton } from "@/components/RunButton";
import { SectorChart } from "@/components/SectorChart";
import { attempt, Empty, Failed } from "@/components/States";
import { StepBar } from "@/components/StepBar";
import { ValuationRow } from "@/components/ValuationRow";
import { DisplayState, ExpiredBadge, rowClass } from "@/components/Validity";
import { CHANNEL_LABEL } from "@/lib/collection";
import type { DataSource, SecuritySummary } from "@/lib/data/types";
import { HORIZON_ROWS, ROLE_RANK } from "@/lib/data/types";
import { CLASS_LABEL, etDateTime, label, pct, pp, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { moveTargets } from "@/lib/moverange";
import { pageContext, type SearchParams } from "@/lib/page";
import { sectorView } from "@/lib/relative";
import { stepData } from "@/lib/steps";

export const dynamic = "force-dynamic";

const SHORT_ROWS = ["tgt_regular_60m_v1", "tgt_regular_60m_move_v1", "tgt_regular_to_close_v1", "tgt_next_regular_session_v1"];
const REF_ID = "sec_soxx"; // D-08 reference ETF
const MARKET_STATE: Record<string, string> = { pre_market: "Pre-market", regular: "Regular session", post_market: "After hours", closed: "Closed", halted: "Halted" };
const EXPL: Record<string, string> = { supported: "Supported", partial: "Partly explained", insufficient: "Insufficient evidence" };
const EXPL_CLS: Record<string, string> = { supported: "ok", partial: "warn", insufficient: "bad" };
const READY: Record<string, [string, string]> = {
  ready: ["Ready", "ok"],
  missing_inputs: ["Missing inputs", "bad"],
  manual_review: ["Manual review", "warn"],
  not_applicable: ["Not applicable", ""],
};
const SECTIONS: [string, string][] = [
  ["observed_facts", "Observed facts"],
  ["possible_drivers", "Possible drivers (conditional)"],
  ["counter_evidence", "Counter-evidence"],
  ["unexplained", "Unexplained"],
  ["concurrent_events", "Meanwhile (not treated as causes)"],
];
type Statement = string | { text: string };
type Readiness = Record<string, { status?: string; reason?: string; allowed_models?: string[] } | undefined>;
const words = (s: string | undefined) => (s ? s.replace(/_/g, " ") : "—");

async function sector(db: DataSource, s: SecuritySummary) {
  const bm = s.snapshot?.benchmark_version_id ?? `bmv_semis_peer_ex_${s.ticker.toLowerCase()}_v1`;
  const bench = await db.benchmark(bm);
  if (!bench) return { view: null, bm, reason: `Peer basket ${bm} not found.` };
  const weights = Object.fromEntries(bench.constituents.map((c) => [c.security_id, c.weight]));
  const from = new Date(Date.now() - 120 * 86_400_000).toISOString().slice(0, 10);
  const bars = await db.dailyBars([s.security_id, REF_ID, ...Object.keys(weights)], from);
  const view = sectorView(s.security_id, bars, weights, REF_ID, Date.now());
  return { view, bm, reason: view ? null : "No daily closes for this stock and its peer basket yet." };
}

// Stock detail (DP 2.07, 2.22, 2.25, 2.26; prototype "stock detail"): header with ticker switcher, the three-step bar,
// market card (last official close and the latest snapshot), current explanation, sector performance from daily
// closes, prediction readiness, latest forecast per target, forecast vs actual, evidence summary, all predictions, events.
export default async function Stock({ params, searchParams }: { params: Promise<{ ticker: string }>; searchParams: SearchParams }) {
  const { ticker } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const sr = await attempt(() => db.security(ticker));
  if (!sr.ok) return <Failed error={sr.error} retry={`/stock/${ticker}`} />;
  const s = sr.data;
  if (!s) notFound();
  const researcher = ROLE_RANK[viewer.role] >= ROLE_RANK.researcher; // shadow ranges are internal_shadow (researcher+)
  const [pr, er, fr, secs, sec, hr, mr] = await Promise.all([
    attempt(() => db.predictions({ security_id: s.security_id, limit: 50 })),
    attempt(() => db.events({ security_id: s.security_id })),
    attempt(() => db.forecastVsActual(s.security_id)),
    db.listSecurities().catch(() => [] as SecuritySummary[]),
    attempt(() => sector(db, s)),
    attempt(() => db.headlines(s.security_id, 10)),
    attempt(() => (researcher ? db.moveRanges(s.security_id, 200) : Promise.resolve([]))),
  ]);
  const sn = s.snapshot;
  const vs = pr.ok ? await db.validity(pr.data.map((p) => p.prediction_id)).catch(() => ({}) as Record<string, never>) : {};
  const steps = await stepData(db, viewer, s, pr.ok ? Object.values(vs).filter((v) => v.display_state === "current").length : undefined);
  const analysis = steps.reasoning?.analyses[0] ?? null;
  const expl = (analysis?.market_explanation ?? null) as Record<string, Statement[] | undefined> | null;
  const readiness = (sn?.prediction_readiness ?? null) as Readiness | null;
  const tickers = secs.filter((x) => x.coverage_tier === "pilot" || x.coverage_tier === "batch2" || x.coverage_tier === "batch3" || x.security_id === s.security_id);
  const preds = pr.ok ? pr.data : [];
  const newest = [...preds].sort((a, b) => String(b.published_at ?? "").localeCompare(String(a.published_at ?? "")));
  const latest = [...SHORT_ROWS, ...HORIZON_ROWS].map((row) => ({ row, p: newest.find((p) => p.target_row_id === row) ?? null })).filter((x) => x.p);
  const kept = (steps.collection?.items ?? []).filter((i) => i.disposition === "kept").slice(0, 12);
  const sv = sec.ok ? sec.data.view : null;

  return (
    <main>
      <div className="pagehead">
        <div>
          <h1>
            {s.ticker} <small className="muted">{s.legal_name}</small>
          </h1>
          <div className="muted small">
            <code>{s.security_id}</code>
            {sec.ok && (
              <>
                {" "}· peer basket <code>{sec.data.bm}</code>
              </>
            )}
            {" "}· {s.coverage_tier}
          </div>
        </div>
        <div className="row">
          {tickers.length > 1 && (
            <nav className="tickers" aria-label="Ticker" data-testid="ticker-switch">
              {tickers.map((x) => (
                <Link key={x.security_id} href={`/stock/${x.ticker}`} className={x.security_id === s.security_id ? "active" : undefined}>
                  {x.ticker}
                </Link>
              ))}
            </nav>
          )}
          <RunButton securityId={s.security_id} />
        </div>
      </div>
      <StepBar ticker={s.ticker} active="overview" d={steps} />

      <div className="cards g3">
        <section className="card" data-testid="market-card">
          <div className="mrow">
            <h2>Market</h2>
            {sn && <span className="badge">{label(MARKET_STATE, sn.market_state)}</span>}
          </div>
          {sv ? (
            <div data-testid="last-close">
              <div className="mrow">
                <span className="price num">{sv.last.close.toFixed(2)}</span>
                <span className="num">{pct(sv.last.day_pct)} vs previous close</span>
              </div>
              <div className="muted small">Official close {etDateTime(sv.last.official_close_ts)}</div>
            </div>
          ) : (
            <p className="muted small">No daily close yet.</p>
          )}
          <dl className="kv">
            {sv && (
              <>
                <dt>Peer basket</dt>
                <dd className="num">{pct(sv.last.basket_day_pct)}</dd>
                <dt>Relative</dt>
                <dd className="num">{pp(sv.last.rel_day_pp)}</dd>
              </>
            )}
            {sn ? (
              <>
                <dt>Latest snapshot</dt>
                <dd>
                  {etDateTime(sn.analysis_as_of)} · {pct(sn.day_return_pct ?? null)} · {pp(sn.day_relative_pp ?? null)} vs basket
                </dd>
                <dt>Trigger</dt>
                <dd>
                  <code>{sn.trigger_type}</code>
                </dd>
                <dt>Data</dt>
                <dd>
                  <QualityBadge quality={sn.data_quality} lastValidAt={sn.last_valid_at} />{" "}
                  {s.snapshot_expired && <ExpiredBadge validUntil={sn.valid_until} />}
                </dd>
                <dt>Valid until</dt>
                <dd>{etDateTime(sn.valid_until)}</dd>
              </>
            ) : (
              <>
                <dt>Snapshot</dt>
                <dd className="muted">No snapshot yet.</dd>
              </>
            )}
          </dl>
        </section>

        <section className="card span2" data-testid="explanation-card">
          <div className="mrow">
            <h2>Current explanation</h2>
            {sn && <span className={`badge ${EXPL_CLS[sn.explanation_status] ?? ""}`}>{label(EXPL, sn.explanation_status)}</span>}
          </div>
          {!sn ? (
            <p className="muted">No snapshot yet, so there is no explanation.</p>
          ) : (
            <>
              <p>{sn.explanation_summary}</p>
              {expl ? (
                <div className="cards g2 flat">
                  {SECTIONS.map(([k, title]) => {
                    const list = Array.isArray(expl[k]) ? (expl[k] as Statement[]) : [];
                    return (
                      <div key={k} data-testid={`overview-${k}`}>
                        <h3>{title}</h3>
                        {list.length ? (
                          <ul className="list">
                            {list.map((st, i) => (
                              <li key={i}>{typeof st === "string" ? st : st.text}</li>
                            ))}
                          </ul>
                        ) : (
                          <p className="muted small">None</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="muted small">No event analysis for this snapshot: market facts only, no new catalyst found.</p>
              )}
              <ValuationRow explanation={analysis?.market_explanation} />
              <p className="small muted">
                Relative return describes the move; it does not by itself prove which news caused it.{" "}
                <Link href={`/stock/${s.ticker}/reasoning`}>See the reasoning ({steps.traceSteps} steps, with citations) →</Link>
              </p>
            </>
          )}
        </section>

        <section className="card span2" data-testid="sector-card">
          <div className="mrow">
            <h2>Sector performance</h2>
            <span className="chip">daily closes{sv ? ` · from ${sv.base}` : ""}</span>
          </div>
          {!sec.ok ? (
            <Failed error={sec.error} retry={`/stock/${s.ticker}`} />
          ) : sv ? (
            <SectorChart points={sv.points} ticker={s.ticker} refName="SOXX" />
          ) : (
            <p className="muted">{sec.data.reason}</p>
          )}
        </section>

        <section className="card" data-testid="readiness-card">
          <h2>Forecast readiness</h2>
          {readiness ? (
            <dl className="kv">
              {(["stock_reaction", "event_outcome"] as const).map((k) => {
                const r = readiness[k];
                const [txt, cls] = READY[r?.status ?? ""] ?? [words(r?.status), ""];
                return (
                  <div key={k} style={{ display: "contents" }}>
                    <dt>{k === "stock_reaction" ? "Stock reaction" : "Event outcome"}</dt>
                    <dd data-testid={`ready-${k}`}>
                      <span className={`badge ${cls}`}>{txt}</span>
                      <div className="small muted">
                        {words(r?.reason)}
                        {r?.allowed_models?.length ? ` · models: ${r.allowed_models.join(", ")}` : ""}
                      </div>
                    </dd>
                  </div>
                );
              })}
            </dl>
          ) : (
            <p className="muted">No snapshot yet.</p>
          )}
          <p className="small">
            <Link href="#predictions">→ All predictions</Link>
            <br />
            <Link href="/events">→ Open events</Link>
          </p>
        </section>

        <section className="card span-all" data-testid="latest-by-target">
          <h2>Latest forecast per target</h2>
          {latest.length === 0 ? (
            <p className="muted">No forecasts yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Target</th>
                    <th>Published</th>
                    <th>Status</th>
                    <th>Call</th>
                    <th>Display</th>
                  </tr>
                </thead>
                <tbody>
                  {latest.map(({ row, p }) => {
                    const probs = (p!.probabilities ?? null) as Record<string, number> | null;
                    const call = p!.predicted_class;
                    return (
                      <tr key={row} data-testid={`latest-${row}`}>
                        <td>
                          <Link href={`/predictions/${p!.prediction_id}`}>{label(TARGET_LABEL, row)}</Link>
                        </td>
                        <td>{etDateTime(p!.published_at ?? null)}</td>
                        <td>{label(STATUS_LABEL, p!.status)}</td>
                        <td>
                          {call ? `${label(CLASS_LABEL, call)}${probs?.[call] != null ? ` ${Math.round(probs[call] * 100)}%` : ""}` : (p!.abstain_reason ?? "Move range")}
                        </td>
                        <td>
                          <DisplayState v={vs[p!.prediction_id]} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <h2>Forecast vs actual</h2>
      {!fr.ok ? <Failed error={fr.error} retry={`/stock/${ticker}`} /> : <ForecastVsActualCard view={fr.data ?? { rows: [], rollups: [] }} now={new Date().toISOString()} />}

      {researcher &&
        (!mr.ok ? <Failed error={mr.error} retry={`/stock/${s.ticker}`} /> : <MoveRangeCard targets={moveTargets(mr.data, HORIZON_ROWS, Date.now())} />)}

      <section className="card" data-testid="headlines-card">
        <div className="mrow">
          <h2>Recent headlines</h2>
          <span className="chip">Alpaca free news · headlines only, not analysed</span>
        </div>
        {!hr.ok ? (
          <Failed error={hr.error} retry={`/stock/${s.ticker}`} />
        ) : hr.data.length === 0 ? (
          <p className="muted">No headlines tagged {s.ticker} yet (researcher access needed).</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Published</th>
                  <th>Headline</th>
                  <th>Received</th>
                </tr>
              </thead>
              <tbody>
                {hr.data.map((h) => (
                  <tr key={h.doc_version_id} data-testid={`headline-${h.doc_id}`}>
                    <td>{etDateTime(h.source_published_at)}</td>
                    <td>
                      {h.canonical_url ? (
                        <a href={h.canonical_url} target="_blank" rel="noopener noreferrer">
                          {h.title}
                        </a>
                      ) : (
                        h.title
                      )}
                    </td>
                    <td className="muted small">{etDateTime(h.received_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="small muted">A headline near a move does not prove it caused the move.</p>
      </section>

      {steps.canSeeCollection && (
        <section className="card" data-testid="evidence-card">
          <div className="mrow">
            <h2>Evidence summary</h2>
            <Link className="small" href={`/stock/${s.ticker}/collection`}>
              All {steps.collection?.total ?? 0} collected items (step 1) →
            </Link>
          </div>
          {kept.length === 0 ? (
            <p className="muted">No new catalyst found in the monitored sources; the snapshot still updates from market data and the calendar.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Item</th>
                    <th>First public</th>
                    <th>Received</th>
                    <th>Available</th>
                    <th>Event</th>
                  </tr>
                </thead>
                <tbody>
                  {kept.map((i) => (
                    <tr key={i.item_id} data-testid={`evidence-${i.item_id}`}>
                      <td>{label(CHANNEL_LABEL, i.channel)}</td>
                      <td>
                        <Link href={`/stock/${s.ticker}/collection?item=${encodeURIComponent(i.item_id)}#item-${i.item_id}`}>{i.title}</Link>
                      </td>
                      <td>
                        {etDateTime(i.source_published_at ?? null)} <span className="muted small">({i.source_published_precision ?? "unknown"})</span>
                      </td>
                      <td>{etDateTime(i.received_at ?? null)}</td>
                      <td>{etDateTime(i.available_at ?? null)}</td>
                      <td>{i.linked_event_id ? <Link href={`/events/${i.linked_event_id}`}>{i.linked_event_id}</Link> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <h2 id="predictions">③ All predictions</h2>
      {!pr.ok ? (
        <Failed error={pr.error} retry={`/stock/${ticker}`} />
      ) : pr.data.length === 0 ? (
        <Empty>No predictions to show yet.</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Target</th>
                <th>Published</th>
                <th>Status</th>
                <th>Display</th>
                <th>Call</th>
              </tr>
            </thead>
            <tbody>
              {pr.data.slice(0, 20).map((p) => (
                <tr key={p.prediction_id} className={rowClass(vs[p.prediction_id])} data-testid={`row-${p.prediction_id}`}>
                  <td>
                    <Link href={`/predictions/${p.prediction_id}`}>{label(TARGET_LABEL, p.target_row_id)}</Link>
                  </td>
                  <td>{etDateTime(p.published_at ?? null)}</td>
                  <td>{label(STATUS_LABEL, p.status)}</td>
                  <td>
                    <DisplayState v={vs[p.prediction_id]} />
                  </td>
                  <td>
                    {p.predicted_class ? label(CLASS_LABEL, p.predicted_class) : p.abstain_reason ?? "Move range"}
                    {p.sampling_rule === "user_supplement" && <span className="badge warn"> Includes user supplement</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>Related events</h2>
      {!er.ok ? (
        <Failed error={er.error} retry={`/stock/${ticker}`} />
      ) : er.data.length === 0 ? (
        <Empty>No related events from the monitored sources yet.</Empty>
      ) : (
        <ul>
          {er.data.map((e) => (
            <li key={e.event.event_id}>
              <Link href={`/events/${e.event.event_id}`}>{e.event.identity_key}</Link> <span className="badge">{e.event.progress_status}</span>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
