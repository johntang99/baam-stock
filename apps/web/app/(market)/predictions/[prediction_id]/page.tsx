import Link from "next/link";
import { notFound } from "next/navigation";

import { ProbBars } from "@/components/ProbBars";
import { RelativeChart } from "@/components/RelativeChart";
import { attempt, Failed } from "@/components/States";
import { DisplayState } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, pct, pp, STATUS_LABEL, TARGET_LABEL, TRACK_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";
import { forecastChart, horizonSessions } from "@/lib/relative";
import type { DataSource } from "@/lib/data/types";
import { HORIZON_ROWS } from "@/lib/data/types";

export const dynamic = "force-dynamic";

const SHORT_ROWS = ["tgt_regular_60m_v1", "tgt_regular_60m_move_v1", "tgt_regular_to_close_v1", "tgt_next_regular_session_v1"];
const TIER_NOTE: Record<string, string> = {
  internal_shadow: "Model in validation: internal shadow forecast, not shown to users and not used for trade signals.",
  internal_research: "Internal research forecast: not shown to users.",
};

type Q = { p10?: number; p50?: number; p80?: number; p90?: number };

async function chartData(db: DataSource, p: { security_id: string; published_at?: string | null; target_row_id: string; locked?: unknown }) {
  const bm = (p.locked as { benchmark_version_id?: string } | null)?.benchmark_version_id;
  if (!bm || !p.published_at) return { model: null, reason: "This forecast has no locked peer basket." };
  const bench = await db.benchmark(bm);
  if (!bench) return { model: null, reason: `Peer basket ${bm} not found.` };
  const weights = Object.fromEntries(bench.constituents.map((c) => [c.security_id, c.weight]));
  const from = new Date(Date.parse(p.published_at) - 130 * 86_400_000).toISOString().slice(0, 10);
  const bars = await db.dailyBars([p.security_id, ...Object.keys(weights)], from);
  const model = forecastChart(p, bars, weights, Date.now());
  return { model, reason: model ? null : "No daily closes for this stock and its peer basket around the publication date." };
}

// Prediction detail (DC §6 GET /api/predictions/{id}; prototype "short-term forecast"): relative-performance chart with
// the forecast window, probability bars and threshold, interval, settlement, locked inputs and the forecast history.
export default async function PredictionPage({
  params,
  searchParams,
}: {
  params: Promise<{ prediction_id: string }>;
  searchParams: SearchParams;
}) {
  const { prediction_id } = await params;
  const { db } = await pageContext(searchParams);
  const r = await attempt(() => db.prediction(prediction_id));
  if (!r.ok) return <Failed error={r.error} retry={`/predictions/${prediction_id}`} />;
  if (!r.data) notFound();
  const { prediction: p, target: t, settlements, validity: v } = r.data;
  const probs = (p.probabilities ?? null) as Record<string, number> | null;
  const scenarios = (p.scenarios ?? null) as { outcome: string; label: string }[] | null;
  const cond = (t?.condition ?? null) as { condition_outcome?: string; trigger_deadline_at?: string; inner_target_id?: string } | null;
  const interval = ((p.interval as { quantiles?: Q } | null)?.quantiles ?? null) as Q | null;
  const moves = (p.move_quantiles ?? null) as Q | null;
  const isStock = !t || t.track === "stock_reaction";
  const mid = HORIZON_ROWS.includes(p.target_row_id);
  const k = horizonSessions(p.target_row_id);

  // ticker switcher, target tabs and history (best effort: the page still renders without them)
  const [secs, same, sibling] = await Promise.all([
    db.listSecurities().catch(() => []),
    db.predictions({ security_id: p.security_id, limit: 200 }).catch(() => []),
    db.predictions({ target_id: p.target_row_id.replace(/^tgt_/, "").replace(/_v\d+$/, ""), limit: 300 }).catch(() => []),
  ]);
  const tickerOf = new Map(secs.map((s) => [s.security_id, s.ticker]));
  const ticker = tickerOf.get(p.security_id) ?? p.security_id.replace(/^sec_/, "").toUpperCase();
  const newest = <T extends { published_at?: string | null }>(xs: T[]) =>
    [...xs].sort((a, b) => String(b.published_at ?? "").localeCompare(String(a.published_at ?? "")));
  const tabRows = mid ? HORIZON_ROWS : SHORT_ROWS;
  const tabs = tabRows.map((row) => ({ row, p: newest(same.filter((x) => x.target_row_id === row))[0] }));
  const tickers = secs
    .map((s) => ({ s, p: newest(sibling.filter((x) => x.security_id === s.security_id && x.target_row_id === p.target_row_id))[0] }))
    .filter((x) => x.p || x.s.security_id === p.security_id);
  const history = newest(same.filter((x) => x.target_row_id === p.target_row_id)).slice(0, 20);
  const chart = isStock ? await attempt(() => chartData(db, p)) : null;
  const reporting = settlements.find((s) => s.is_reporting_version) ?? settlements.at(-1) ?? null;
  const thr = (p.threshold_pp ?? null) as number | null;

  return (
    <main>
      <div className="pagehead">
        <div>
          <h1>
            {isStock ? `${ticker} · ` : ""}
            {TARGET_LABEL[p.target_row_id] ?? (t ? `${label(TRACK_LABEL, t.track)} · ${label(TARGET_LABEL, t.target_id)}` : p.target_row_id)}{" "}
            <span className="zh" lang="zh-CN">预测详情</span>
          </h1>
          <div className="muted small">
            <code>{p.prediction_id}</code> · published {etDateTime(p.published_at ?? null)}
          </div>
        </div>
        {tickers.length > 1 && (
          <nav className="tickers" aria-label="Ticker" data-testid="ticker-switch">
            {tickers.map(({ s, p: q }) => (
              <Link key={s.security_id} href={`/predictions/${q?.prediction_id ?? p.prediction_id}`} className={s.security_id === p.security_id ? "active" : undefined}>
                {s.ticker}
              </Link>
            ))}
          </nav>
        )}
      </div>
      {isStock && (
        <nav className="tabs" aria-label="Target" data-testid="target-tabs">
          {tabs.map(({ row, p: q }) =>
            q ? (
              <Link key={row} href={`/predictions/${q.prediction_id}`} className={row === p.target_row_id ? "active" : undefined}>
                {label(TARGET_LABEL, row)}
              </Link>
            ) : (
              <a key={row} className="disabled" aria-disabled="true">
                {label(TARGET_LABEL, row)}
              </a>
            ),
          )}
        </nav>
      )}
      {v?.display_state === "superseded" && v.superseded_by && (
        <p className="banner" data-testid="superseded-banner">
          This prediction has been superseded by a newer version (kept read-only, not part of the current display). <Link href={`/predictions/${v.superseded_by}`}>View new version {v.superseded_by} →</Link>
        </p>
      )}
      {v?.display_state === "expired" && (
        <p className="banner warn" data-testid="expired-banner">
          Past its validity ({etDateTime(p.valid_until ?? null)}), awaiting settlement.
        </p>
      )}
      {p.supersedes_prediction_id && (
        <p className="muted" data-testid="supersedes-note">
          Revised from <Link href={`/predictions/${p.supersedes_prediction_id}`}>{p.supersedes_prediction_id}</Link>
        </p>
      )}

      <div className={`cards g3${v?.display_state === "superseded" ? " superseded" : ""}`}>
        {chart && (
          <section className="card span2" data-testid="chart-card">
            <div className="mrow">
              <h2>Relative to peer basket</h2>
              <span className="chip">daily closes</span>
            </div>
            {!chart.ok ? (
              <p className="notice bad">Could not load prices: {chart.error instanceof Error ? chart.error.message : String(chart.error)}</p>
            ) : chart.data.model ? (
              <>
                <RelativeChart model={chart.data.model} ticker={ticker} thresholdPp={thr} interval={interval} settledPp={reporting?.relative_return_pp ?? null} />
                <p className="small muted">
                  {chart.data.model.baseIsWindowStart
                    ? `Measured from the ${chart.data.model.base} close, where the forecast window starts.`
                    : k != null
                      ? `The window starts at the next official close after publication; until then the path is measured from the last close (${chart.data.model.base}).`
                      : `Daily context only: measured from the last close before publication (${chart.data.model.base}); the intraday path is not charted.`}{" "}
                  Total return (dividends and splits applied), basket weighted as locked. Above the upper dashed line the outcome is Outperform, below the lower
                  one Underperform, in between Flat.
                </p>
              </>
            ) : (
              <p className="notice">{chart.data.reason}</p>
            )}
          </section>
        )}

        <section className={`card${chart ? "" : " span2"}`} data-testid="forecast-card">
          <div className="mrow">
            <h2>Forecast</h2>
            <span className="badge">{label(STATUS_LABEL, p.status)}</span>
          </div>
          {p.display_tier && TIER_NOTE[p.display_tier] && <p className="notice warn small">{TIER_NOTE[p.display_tier]}</p>}
          {probs ? (
            <ProbBars probs={probs} predicted={p.predicted_class ?? null} />
          ) : (
            <p className="notice">{p.status === "abstained" ? `Abstained${p.abstain_reason ? `: ${p.abstain_reason}` : ""}.` : "No probabilities to show."}</p>
          )}
          {thr != null && (
            <p className="small muted" data-testid="threshold-note">
              Classes are relative to the peer basket: Flat within ±{thr.toFixed(2)}pp
              {p.sigma_hat_pp != null ? ` (k ${(thr / Number(p.sigma_hat_pp)).toFixed(2)} × σ̂ ${Number(p.sigma_hat_pp).toFixed(2)}pp, locked at publication)` : ""}.
            </p>
          )}
          {interval && (
            <>
              <h3 className="sub">Relative return range</h3>
              <dl className="kv" data-testid="interval">
                <dt>p10</dt>
                <dd>{pp(interval.p10)}</dd>
                <dt>Median</dt>
                <dd>{pp(interval.p50)}</dd>
                <dt>p90</dt>
                <dd>{pp(interval.p90)}</dd>
              </dl>
            </>
          )}
          {moves && (
            <>
              <h3 className="sub">Expected move size</h3>
              <dl className="kv" data-testid="move-card">
                <dt>|relative| median</dt>
                <dd>{pp(moves.p50).replace("+", "")}</dd>
                <dt>80th percentile</dt>
                <dd>{pp(moves.p80).replace("+", "")}</dd>
                <dt>90th percentile</dt>
                <dd>{pp(moves.p90).replace("+", "")}</dd>
              </dl>
            </>
          )}
          <h3 className="sub">Timing</h3>
          <dl className="kv">
            <dt>Display</dt>
            <dd>
              <DisplayState v={v} />
            </dd>
            <dt>Window end</dt>
            <dd>{etDateTime(p.target_end_at ?? null)}</dd>
            <dt>Valid until</dt>
            <dd>{etDateTime(p.valid_until ?? null)}</dd>
            <dt>Sampling</dt>
            <dd>
              {p.sampling_rule} · {p.is_primary ? "primary score" : "not primary score"}
            </dd>
          </dl>
          <h3 className="sub">Settlement</h3>
          {reporting ? (
            <dl className="kv" data-testid="settlement-box">
              {reporting.stock_return_pct != null && (
                <>
                  <dt>{ticker}</dt>
                  <dd>{pct(reporting.stock_return_pct)}</dd>
                  <dt>Peer basket</dt>
                  <dd>{pct(reporting.benchmark_return_pct ?? null)}</dd>
                </>
              )}
              <dt>Relative</dt>
              <dd>{pp(reporting.relative_return_pp ?? null)}</dd>
              <dt>Outcome</dt>
              <dd>
                {reporting.outcome_class ? label(CLASS_LABEL, reporting.outcome_class) : reporting.triggered === false ? "Not triggered" : (reporting.invalid_reason ?? "—")}
                {reporting.outcome_class && p.predicted_class && (
                  <> · {reporting.outcome_class === p.predicted_class ? <span className="badge ok">Hit</span> : <span className="badge bad">Miss</span>}</>
                )}
              </dd>
            </dl>
          ) : (
            <p className="muted small">Not settled yet{p.target_end_at ? `: settles after the window ends (${etDateTime(p.target_end_at)}).` : "."}</p>
          )}
        </section>

        {t && !isStock && (
          <section className="card span-all" data-testid="event-question">
            <h2>{label(TRACK_LABEL, t.track)}</h2>
            <dl className="kv">
              {t.question && (
                <>
                  <dt>Question</dt>
                  <dd>{t.question}</dd>
                  <dt>Deadline</dt>
                  <dd>{etDateTime(t.deadline_at ?? null)} (judged by the first official public confirmation)</dd>
                  <dt>Confirmation sources</dt>
                  <dd>{(t.confirm_sources ?? []).join(", ") || "—"}</dd>
                </>
              )}
              {cond && (
                <>
                  <dt>Condition</dt>
                  <dd>
                    If {label(CLASS_LABEL, cond.condition_outcome)}, then {label(TARGET_LABEL, cond.inner_target_id)} (measured from the first synchronized eligible quote after the trigger)
                  </dd>
                  <dt>Trigger deadline</dt>
                  <dd>{etDateTime(cond.trigger_deadline_at ?? null)}; not triggered by the deadline → not triggered, excluded from the hit rate and counted only in the trigger rate</dd>
                </>
              )}
              {scenarios && (
                <>
                  <dt>Scenarios</dt>
                  <dd>{scenarios.map((x) => x.label).join(" / ")}</dd>
                </>
              )}
            </dl>
          </section>
        )}

        <section className="card" data-testid="locked-inputs">
          <h2>Locked inputs</h2>
          {p.locked && typeof p.locked === "object" ? (
            <dl className="kv small">
              {Object.entries(p.locked as Record<string, unknown>).map(([key, val]) => (
                <div key={key} style={{ display: "contents" }}>
                  <dt>{key}</dt>
                  <dd>
                    <code>{typeof val === "object" ? JSON.stringify(val) : String(val)}</code>
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="muted small">—</p>
          )}
        </section>

        <section className="card span2">
          <h2>Settlement versions</h2>
          {settlements.length === 0 ? (
            <p className="muted">Not settled yet.</p>
          ) : (
            <ul>
              {settlements.map((s) => (
                <li key={s.settlement_id}>
                  v{s.settlement_version}
                  {s.is_reporting_version ? " (reporting version)" : ""}:{" "}
                  {s.outcome_class ? label(CLASS_LABEL, s.outcome_class) : s.triggered === false ? "Not triggered" : (s.invalid_reason ?? "—")}
                  {s.relative_return_pp != null ? `, relative ${pp(s.relative_return_pp)}` : ""} · {etDateTime(s.settled_at)}
                  {(s.public_confirmation_at || s.legal_effective_at) && (
                    <>
                      <br />
                      Public confirmation {etDateTime(s.public_confirmation_at ?? null)} · Legally effective {etDateTime(s.legal_effective_at ?? null)}
                    </>
                  )}
                  {s.triggered && (
                    <>
                      <br />
                      Triggered at {etDateTime(s.triggered_at ?? null)}
                    </>
                  )}
                  <br />
                  <small className="muted">{s.reason_text}</small>
                </li>
              ))}
            </ul>
          )}
        </section>

        {isStock && history.length > 0 && (
          <section className="card span-all" data-testid="history">
            <h2>
              {ticker} · {label(TARGET_LABEL, p.target_row_id)}: recent forecasts
            </h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Published</th>
                    <th>Status</th>
                    <th>Call</th>
                    <th>Probability</th>
                    <th>Window end</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((q) => {
                    const pr = (q.probabilities ?? null) as Record<string, number> | null;
                    const top = q.predicted_class && pr ? pr[q.predicted_class] : null;
                    return (
                      <tr key={q.prediction_id} className={q.prediction_id === p.prediction_id ? "sel" : undefined}>
                        <td>
                          {q.prediction_id === p.prediction_id ? (
                            <strong>{etDateTime(q.published_at ?? null)}</strong>
                          ) : (
                            <Link href={`/predictions/${q.prediction_id}`}>{etDateTime(q.published_at ?? null)}</Link>
                          )}
                        </td>
                        <td>{label(STATUS_LABEL, q.status)}</td>
                        <td>{q.predicted_class ? label(CLASS_LABEL, q.predicted_class) : "—"}</td>
                        <td>{top != null ? `${(top * 100).toFixed(0)}%` : "—"}</td>
                        <td>{etDateTime(q.target_end_at ?? null)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
