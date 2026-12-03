import Link from "next/link";
import { notFound } from "next/navigation";

import { ForecastVsActualCard } from "@/components/ForecastVsActualCard";
import { QualityBadge } from "@/components/QualityBadge";
import { RunButton } from "@/components/RunButton";
import { attempt, Empty, Failed } from "@/components/States";
import { StepBar } from "@/components/StepBar";
import { DisplayState, ExpiredBadge, rowClass } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, pct, pp, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";
import { stepData } from "@/lib/steps";

export const dynamic = "force-dynamic";

// Stock detail (DP 2.07, 2.22, 2.25, 2.26): the three-step bar (① collection → ② reasoning → ③ predictions), snapshot (quality, expiry), forecast vs actual card, latest predictions, events; the "Run" button starts a live run (DP 2.08).
export default async function Stock({ params, searchParams }: { params: Promise<{ ticker: string }>; searchParams: SearchParams }) {
  const { ticker } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const sr = await attempt(() => db.security(ticker));
  if (!sr.ok) return <Failed error={sr.error} retry={`/stock/${ticker}`} />;
  const s = sr.data;
  if (!s) notFound();
  const [pr, er, fr] = await Promise.all([
    attempt(() => db.predictions({ security_id: s.security_id, limit: 20 })),
    attempt(() => db.events({ security_id: s.security_id })),
    attempt(() => db.forecastVsActual(s.security_id)),
  ]);
  const sn = s.snapshot;
  const vs = pr.ok ? await db.validity(pr.data.map((p) => p.prediction_id)).catch(() => ({}) as Record<string, never>) : {};
  const steps = await stepData(db, viewer, s, pr.ok ? Object.values(vs).filter((v) => v.display_state === "current").length : undefined);
  return (
    <main>
      <div className="row">
        <h1>
          {s.ticker} <small className="muted">{s.legal_name}</small>
        </h1>
        <RunButton securityId={s.security_id} />
      </div>
      <StepBar ticker={s.ticker} active="overview" d={steps} />
      {sn ? (
        <section className="card">
          <dl className="kv">
            <dt>Day change</dt>
            <dd className="num">{pct(sn.day_return_pct ?? null)}</dd>
            <dt>vs basket</dt>
            <dd>{pp(sn.day_relative_pp ?? null)}</dd>
            <dt>Market state</dt>
            <dd>{sn.market_state}</dd>
            <dt>Explanation</dt>
            <dd>{sn.explanation_summary}</dd>
            <dt>Data</dt>
            <dd>
              <QualityBadge quality={sn.data_quality} lastValidAt={sn.last_valid_at} />{" "}
              {s.snapshot_expired && <ExpiredBadge validUntil={sn.valid_until} />}
            </dd>
            <dt>Snapshot as of</dt>
            <dd>
              {etDateTime(sn.analysis_as_of)} · valid until {etDateTime(sn.valid_until)}
            </dd>
          </dl>
        </section>
      ) : (
        <Empty>No snapshot yet.</Empty>
      )}
      <h2>Forecast vs actual</h2>
      {!fr.ok ? <Failed error={fr.error} retry={`/stock/${ticker}`} /> : <ForecastVsActualCard view={fr.data ?? { rows: [], rollups: [] }} />}
      <h2 id="predictions">③ Latest predictions</h2>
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
              {pr.data.map((p) => (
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
