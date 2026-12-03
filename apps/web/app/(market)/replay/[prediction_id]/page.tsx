import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { FvaChart } from "@/components/FvaChart";
import { ProbBars } from "@/components/ProbBars";
import { RelativeChart } from "@/components/RelativeChart";
import { ReplayPlay } from "@/components/ReplayPlay";
import { attempt } from "@/components/States";
import { getViewer } from "@/lib/data";
import type { SecuritySummary } from "@/lib/data/types";
import { HORIZON_ROWS } from "@/lib/data/types";
import { forecastChartData } from "@/lib/forecast-chart";
import { CLASS_LABEL, etDateTime, label, pct, pp, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";
import { fmt, loadReport } from "@/lib/replay";

export const dynamic = "force-dynamic";

const STEPS = ["Locked inputs", "Published", "Start quote", "Window", "Settlement"];
const LAST = STEPS.length;
const LOCKED = [
  "target_definition_version",
  "quote_rule_version",
  "benchmark_version_id",
  "calendar_version",
  "model_version_id",
  "calibration_version",
  "schema_version",
  "sigma_model_version",
  "sigma_hat_pp",
  "threshold_k",
  "threshold_pp",
  "feature_set_version",
] as const;
type FPoint = { min: number; p10?: number; p50?: number; p90?: number };
type APoint = { min: number; relative_pp: number };
type Q = { p10?: number; p50?: number; p90?: number };

// Forecast replay (DP 1.19; prototype "forecast replay"): step through one locked forecast using only what was
// available at publication — 1 locked inputs, 2 published forecast, 3 start quote, 4 the window's path, 5 the
// settlement (the outcome is revealed only here). The `sr replay` report (checks, quotes) is shown when one exists.
export default async function ReplayPrediction({ params, searchParams }: { params: Promise<{ prediction_id: string }>; searchParams: SearchParams }) {
  if (!(await getViewer())) redirect("/login");
  const { prediction_id } = await params;
  const sp = await searchParams;
  const step = Math.min(LAST, Math.max(1, Number(first(sp.step)) || LAST));
  const { db } = await pageContext(Promise.resolve(sp));
  const [dr, report] = await Promise.all([attempt(() => db.prediction(prediction_id)), loadReport(prediction_id)]);
  const detail = dr.ok ? dr.data : null;
  const p = detail?.prediction ?? report?.prediction ?? null;
  if (!p) notFound();
  const settlement = detail?.settlements.find((s) => s.is_reporting_version) ?? detail?.settlements.at(-1) ?? report?.settlement ?? null;
  const secs = await db.listSecurities().catch(() => [] as SecuritySummary[]);
  const ticker = secs.find((s) => s.security_id === p.security_id)?.ticker ?? p.security_id.replace(/^sec_/, "").toUpperCase();
  const mid = HORIZON_ROWS.includes(p.target_row_id);
  const [fva, chart] = await Promise.all([
    mid ? Promise.resolve(null) : db.fvaRow(p.prediction_id).catch(() => null),
    mid ? attempt(() => forecastChartData(db, p)) : Promise.resolve(null),
  ]);
  const probs = (p.probabilities ?? null) as Record<string, number> | null;
  const interval = ((p.interval as { quantiles?: Q } | null)?.quantiles ?? null) as Q | null;
  const locked = (p.locked ?? {}) as Record<string, unknown>;
  const thr = (p.threshold_pp ?? null) as number | null;
  const href = `/replay/${p.prediction_id}`;
  const failed = settlement != null && settlement.invalid_reason != null;
  const fails = report ? report.checks.filter((c) => c.result === "FAIL").length : 0;

  // chart at this step: nothing after the publication before step 3; only the start at step 3; the whole window from 4
  let chartEl: React.ReactNode = <p className="muted">No path recorded for this forecast.</p>;
  if (mid && chart?.ok && chart.data.model) {
    const m = chart.data.model;
    const cut = step <= 2 ? (m.baseIsWindowStart ? m.baseIdx - 1 : m.baseIdx) : step === 3 ? m.baseIdx : m.points.length - 1;
    const shown = { ...m, points: m.points.slice(0, Math.max(1, cut + 1)) };
    chartEl = (
      <RelativeChart
        model={shown}
        ticker={ticker}
        thresholdPp={step >= 2 ? thr : null}
        interval={step >= 2 ? interval : null}
        settledPp={step >= 5 ? ((settlement?.relative_return_pp as number | null | undefined) ?? null) : null}
      />
    );
  } else if (mid && chart) {
    chartEl = <p className="muted">{chart.ok ? chart.data.reason : "The daily chart could not be loaded."}</p>;
  } else if (fva) {
    const fp = ((fva.forecast_path as { points?: FPoint[] } | null)?.points ?? []) as FPoint[];
    const ap = ((fva.actual_path ?? []) as APoint[]).filter((x) => (step >= 4 ? true : step === 3 ? x.min === 0 : false));
    const minutes = Math.max(60, ...fp.map((x) => x.min), ...ap.map((x) => x.min));
    chartEl = <FvaChart forecast={step >= 2 ? fp : []} actual={ap} minutes={minutes} title={`${ticker} ${label(TARGET_LABEL, p.target_row_id)} replay`} />;
  }

  return (
    <main>
      <p className="small">
        <Link href="/replay">← Replay</Link>
      </p>
      <div className="pagehead">
        <div>
          <h1>
            {ticker} · {label(TARGET_LABEL, p.target_row_id)} <span className="zh" lang="zh-CN">预测回放</span>
          </h1>
          <div className="muted small">
            <code>{p.prediction_id}</code> · only data available at publication; the outcome is revealed at step {LAST}
          </div>
        </div>
      </div>
      {report?.synthetic && (
        <p className="notice warn">
          <strong>Synthetic data (fictional)</strong>; does not reflect real market prices.
        </p>
      )}

      <div className="cards g3">
        <section className="card span2" data-testid="replay-player">
          <div className="mrow">
            <ol className="rsteps" data-testid="replay-steps">
              {STEPS.map((s, i) => {
                const n = i + 1;
                const cls = n < step ? "done" : n === step ? (n === LAST && failed ? "fail" : "cur") : "";
                return (
                  <li key={s} className={cls} aria-current={n === step ? "step" : undefined}>
                    <Link href={`${href}?step=${n}`} scroll={false}>
                      {n}. {s}
                    </Link>
                  </li>
                );
              })}
            </ol>
          </div>
          <div className="row">
            <ReplayPlay href={href} step={step} last={LAST} />
            {step > 1 ? (
              <Link className="chip" href={`${href}?step=${step - 1}`} scroll={false} data-testid="replay-prev">
                ← Previous
              </Link>
            ) : null}
            {step < LAST ? (
              <Link className="chip" href={`${href}?step=${step + 1}`} scroll={false} data-testid="replay-next">
                Next →
              </Link>
            ) : null}
          </div>
          <div data-testid={`replay-step-${step}`}>{chartEl}</div>
        </section>

        <section className="card" data-testid="replay-facts">
          <h2>Forecast vs actual</h2>
          <dl className="kv">
            <dt>Status</dt>
            <dd>{step >= LAST ? label(STATUS_LABEL, p.status) : <span className="muted">(revealed at step {LAST})</span>}</dd>
            <dt>Published</dt>
            <dd>{etDateTime(p.published_at ?? null)}</dd>
            <dt>Sampling</dt>
            <dd>
              <code>{p.sampling_rule}</code>
              {p.schedule_slot_id ? ` · ${p.schedule_slot_id}` : ""}
              {p.event_id ? ` · event ${p.event_id}` : ""}
            </dd>
            <dt>Start</dt>
            <dd>{step >= 3 ? (fva?.t0_at ? etDateTime(fva.t0_at) : chart?.ok && chart.data.model ? `close ${chart.data.model.base}` : (p.t0_quote_id ?? "—")) : "—"}</dd>
            <dt>Window end</dt>
            <dd>{etDateTime(p.target_end_at ?? fva?.target_end_at ?? null)}</dd>
          </dl>
          {step >= 2 && probs ? (
            <ProbBars probs={probs} predicted={p.predicted_class ?? null} />
          ) : step >= 2 ? (
            <p className="muted small">{p.abstain_reason ? `Abstained: ${p.abstain_reason}` : "No class probabilities (move-size or scenario forecast)."}</p>
          ) : (
            <p className="muted small">The forecast appears at step 2.</p>
          )}
          <div data-testid="replay-outcome">
            <h3>Outcome</h3>
            {step < LAST ? (
              <p className="muted">(revealed at step {LAST})</p>
            ) : settlement ? (
              <>
                <p>
                  {ticker} {pct((settlement.stock_return_pct as number | null) ?? null)} · basket {pct((settlement.benchmark_return_pct as number | null) ?? null)} · relative{" "}
                  <b>{pp((settlement.relative_return_pp as number | null) ?? null)}</b>
                  {settlement.outcome_class ? ` → ${label(CLASS_LABEL, settlement.outcome_class)}` : ""}{" "}
                  {settlement.hit != null && <span className={`badge ${settlement.hit ? "ok" : "bad"}`}>{settlement.hit ? "Hit" : "Miss"}</span>}
                  {settlement.invalid_reason && <span className="badge bad">{settlement.invalid_reason}</span>}
                </p>
                {settlement.reason_text && <p className="small muted">{settlement.reason_text}</p>}
              </>
            ) : (
              <p className="muted">{p.status === "abstained" ? "Abstained; nothing to settle." : "Not settled yet."}</p>
            )}
          </div>
        </section>

        <section className="card span-all">
          <h2>Locked inputs</h2>
          <dl className="kv small" data-testid="replay-locked">
            {LOCKED.map((k) => (
              <div key={k} style={{ display: "contents" }}>
                <dt>
                  <code>{k}</code>
                </dt>
                <dd>{fmt(locked[k])}</dd>
              </div>
            ))}
          </dl>
        </section>

        {report && (
          <section className="card span-all" data-testid="replay-report">
            <div className="mrow">
              <h2>Replay report</h2>
              <span className={`badge ${fails ? "bad" : "ok"}`}>{fails ? `${fails} checks failed` : "All checks passed"}</span>
            </div>
            <p className="small muted">
              Model {fmt(report.model.model_version_id)} ({fmt(report.model.model_family)}, {fmt(report.model.status)}) · snapshot {fmt(report.snapshot.snapshot_id)} at{" "}
              {fmt(report.snapshot.analysis_as_of)} · start quote {fmt(report.t0_quote?.quote_ts)} mid {fmt(report.t0_quote?.mid)} · end quote{" "}
              {step >= LAST ? `${fmt(report.end_quote?.quote_ts)} mid ${fmt(report.end_quote?.mid)}` : "(step 5)"}
            </p>
            <div className="table-wrap">
              <table>
                <tbody>
                  {report.checks.map((c) => (
                    <tr key={c.check}>
                      <td>{c.check}</td>
                      <td>{c.result}</td>
                      <td>{c.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
      <p className="small muted">For research and validation only; not investment advice.</p>
    </main>
  );
}
