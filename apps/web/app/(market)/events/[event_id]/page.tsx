import Link from "next/link";
import { notFound } from "next/navigation";

import { ProbBars } from "@/components/ProbBars";
import { attempt, Failed } from "@/components/States";
import { ValuationRow } from "@/components/ValuationRow";
import type { SecuritySummary } from "@/lib/data/types";
import { CLASS_LABEL, etDateTime, label, MILESTONE_LABEL, MILESTONE_STATUS_LABEL, pp, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

type Stmt = string | { text: string };
interface Analogues {
  query_version?: string;
  match_keys?: Record<string, string>;
  target_id?: string;
  n?: number;
  period?: { start: string; end: string } | null;
  fallback_applied?: boolean;
  fallback_level?: string;
  insufficient?: boolean;
  median_relative_pp?: number | null;
  iqr_pp?: number | null;
  hit_share_positive?: number | null;
}
interface Impact {
  fact?: string;
  exposure?: string;
  channel?: string;
  relation?: string | null;
  direction?: string;
  horizon?: string;
  industry_template?: string;
  interpretation?: string;
}
interface Condition {
  condition_outcome?: string;
  trigger_deadline_at?: string;
  quote_rule_after_trigger?: string;
  inner_target_id?: string;
}

const PROGRESS: Record<string, [string, string]> = {
  pending: ["Pending", "warn"],
  outcome_confirmed: ["Outcome confirmed", "ok"],
  effective: ["Effective", "ok"],
  terminated: ["Terminated", ""],
};
const FALLBACK: Record<string, string> = { none: "No fallback", drop_subtype: "Subtype dropped", peer_group: "Widened to peer group", sector_wide: "Widened to whole sector" };
const INTERP: Record<string, [string, string]> = {
  direct_exposure: ["Direct exposure", "warn"],
  indirect_exposure: ["Indirect exposure", ""],
  no_direct_exposure: ["No direct exposure", "ok"],
  needs_review: ["Needs review", "bad"],
};
const COND_STATUS: Record<string, string> = { awaiting_trigger: "Awaiting trigger", not_triggered: "Not triggered", awaiting_settlement: "Triggered, awaiting settlement", settled: "Settled" };
const words = (s: string | null | undefined) => (s ? s.replace(/_/g, " ") : "—");
const CATEGORY: Record<string, string> = { m_and_a: "M&A", policy_export: "Export policy", litigation_regulatory: "Litigation / regulatory", earnings_guidance: "Earnings / guidance" };

// Event detail (DC §6 GET /api/events/{id}?version=n; prototype "pending events"): timeline of milestones, the event
// outcome question and its resolution rule, linked stock forecasts, conditional forecasts, and per security the
// analysis (explanation, historical analogues, cross-industry reading) plus every analysis version.
export default async function EventPage({ params, searchParams }: { params: Promise<{ event_id: string }>; searchParams: SearchParams }) {
  const { event_id } = await params;
  const sp = await searchParams;
  const v = first(sp.version);
  const { db } = await pageContext(Promise.resolve(sp));
  const r = await attempt(() => db.event(event_id, v ? Number(v) : undefined));
  if (!r.ok) return <Failed error={r.error} retry={`/events/${event_id}`} />;
  if (!r.data) notFound();
  const { event: e, links, milestones, selected, versions, targets, predictions } = r.data;
  const secs = await db.listSecurities().catch(() => [] as SecuritySummary[]);
  const tick = (id: string) => secs.find((s) => s.security_id === id)?.ticker ?? id.replace(/^sec_/, "").toUpperCase();
  const when = (m: (typeof milestones)[number]) => m.actual_at ?? m.expected_at ?? "";
  const ordered = [...milestones].sort((a, b) => when(a).localeCompare(when(b)));
  const targetOf = new Map(targets.map((t) => [t.target_row_id, t]));
  const outcomeTargets = targets.filter((t) => t.track === "event_outcome");
  const condTargets = targets.filter((t) => t.track === "conditional_scenario" || t.condition);
  const newest = [...predictions].sort((a, b) => String(b.published_at ?? "").localeCompare(String(a.published_at ?? "")));
  const predFor = (row: string) => newest.find((p) => p.target_row_id === row) ?? null;
  const stockPreds = newest.filter((p) => !targetOf.has(p.target_row_id));
  const [progTxt, progCls] = PROGRESS[e.progress_status] ?? [words(e.progress_status), ""];

  return (
    <main>
      <div className="pagehead">
        <div style={{ minWidth: 0 }}>
          <h1 style={{ overflowWrap: "anywhere" }}>
            {e.identity_key} <span className="zh" lang="zh-CN">事件详情</span>
          </h1>
          <div className="row">
            <span className={`badge ${progCls}`}>{progTxt}</span>
            <span className="badge">Evidence: {words(e.evidence_status)}</span>
            <span className="badge">Analysis: {words(e.analysis_status)}</span>
            <span className="muted small">
              <code>{e.event_id}</code> · {CATEGORY[e.category] ?? words(e.category)}
              {e.subtype ? ` / ${words(e.subtype)}` : ""} · first seen {etDateTime(e.first_seen_at)}
            </span>
          </div>
        </div>
      </div>

      <div className="cards g3">
        <section className="card span2" data-testid="timeline-card">
          <h2>Milestones</h2>
          {ordered.length === 0 ? (
            <p className="muted">No milestones yet.</p>
          ) : (
            <ol className="timeline" data-testid="milestones">
              {ordered.map((m) => (
                <li key={m.milestone_id} data-milestone={m.milestone_type} data-status={m.status} className={m.status}>
                  <strong>{label(MILESTONE_LABEL, m.milestone_type)}</strong>{" "}
                  <span className={`badge ${m.status === "occurred" ? "ok" : m.status === "delayed" ? "warn" : ""}`}>{label(MILESTONE_STATUS_LABEL, m.status)}</span>{" "}
                  <span className="small">{m.status === "occurred" ? etDateTime(m.actual_at ?? null) : `expected ${etDateTime(m.expected_at ?? null)}`}</span>
                  {m.decision_body && <span className="muted small"> · {m.decision_body}</span>}
                  {m.evidence_ids.length > 0 && <div className="muted small">Evidence: {m.evidence_ids.join(", ")}</div>}
                </li>
              ))}
            </ol>
          )}
          {ordered.some((m) => m.milestone_type === "regulatory_clearance" && m.status === "occurred") &&
            !ordered.some((m) => m.milestone_type === "closing" && m.status === "occurred") && (
              <p className="notice warn" data-testid="clearance-note">
                Regulatory clearance is not the same as closing; closing must be confirmed separately by an official source such as the company&apos;s 8-K.
              </p>
            )}
        </section>

        <section className="card" data-testid="securities-card">
          <h2>Related securities</h2>
          {links.length === 0 ? (
            <p className="muted">None linked.</p>
          ) : (
            <ul className="plain">
              {links.map((l) => (
                <li key={l.security_id}>
                  <Link href={`/stock/${tick(l.security_id)}`}>{tick(l.security_id)}</Link> <span className="badge">{words(l.relation)}</span>
                  {l.exposure_note && <div className="muted small">{l.exposure_note}</div>}
                </li>
              ))}
            </ul>
          )}
        </section>

        {outcomeTargets.map((t) => {
          const p = predFor(t.target_row_id);
          const scen = ((p?.scenarios ?? null) as { outcome: string; label: string }[] | null) ?? (t.classes ?? []).map((c) => ({ outcome: c, label: words(c) }));
          const res = (t.outcome_resolution ?? null) as { resolving_milestones?: string[]; min_confirmations?: number } | null;
          return (
            <div key={t.target_row_id} style={{ display: "contents" }}>
              <section className="card" data-testid="outcome-card">
                <div className="mrow">
                  <h2>Event outcome</h2>
                  {p && <span className="badge">{label(STATUS_LABEL, p.status)}</span>}
                </div>
                <p>
                  <strong>{t.question}</strong>
                </p>
                <ul className="plain">
                  {scen.map((o) => (
                    <li key={o.outcome}>
                      ○ {o.label} <code className="small">{o.outcome}</code>
                    </li>
                  ))}
                </ul>
                {p?.abstain_reason === "model_not_validated" || p?.display_tier === "scenario_only" ? (
                  <p className="notice">Scenarios only: no outcome model is validated, so no probabilities are shown.</p>
                ) : null}
                <p className="small muted">The event outcome and the stock reaction are forecast and scored separately.</p>
                {p && (
                  <Link className="small" href={`/predictions/${p.prediction_id}`}>
                    Forecast record →
                  </Link>
                )}
              </section>
              <section className="card" data-testid="resolution-card">
                <h2>Resolution rule</h2>
                <dl className="kv small">
                  <dt>Deadline</dt>
                  <dd>{etDateTime(t.deadline_at ?? null)}</dd>
                  <dt>Resolving milestones</dt>
                  <dd>{(res?.resolving_milestones ?? []).map((m) => label(MILESTONE_LABEL, m)).join(", ") || "—"}</dd>
                  <dt>Confirmations needed</dt>
                  <dd>{res?.min_confirmations ?? "—"}</dd>
                  <dt>Confirming sources</dt>
                  <dd>{(t.confirm_sources ?? []).map(words).join(", ") || "—"}</dd>
                  <dt>No result by deadline</dt>
                  <dd>{t.no_result_rule ?? "—"}</dd>
                </dl>
                <p className="small muted">Whether a result came before the deadline is judged by its public confirmation time (D-39).</p>
              </section>
            </div>
          );
        })}

        {condTargets.length > 0 && (
          <section className="card" data-testid="conditional-card">
            <h2>Conditional forecasts</h2>
            {condTargets.map((t) => {
              const c = (t.condition ?? {}) as Condition;
              const p = predFor(t.target_row_id);
              const probs = (p?.probabilities ?? null) as Record<string, number> | null;
              return (
                <div key={t.target_row_id} data-testid={`cond-${t.target_row_id}`}>
                  <div className="mrow">
                    <strong>
                      If {words(c.condition_outcome)} → {label(TARGET_LABEL, `tgt_${c.inner_target_id ?? t.target_id}_v1`)}
                    </strong>
                    {p && <span className="badge">{COND_STATUS[p.status] ?? label(STATUS_LABEL, p.status)}</span>}
                  </div>
                  <dl className="kv small">
                    <dt>Trigger deadline</dt>
                    <dd>{etDateTime(c.trigger_deadline_at ?? null)}</dd>
                    <dt>Measured from</dt>
                    <dd>{c.quote_rule_after_trigger ?? "—"}</dd>
                  </dl>
                  {probs && <ProbBars probs={probs} predicted={p?.predicted_class ?? null} />}
                  {p && (
                    <Link className="small" href={`/predictions/${p.prediction_id}`}>
                      Forecast record →
                    </Link>
                  )}
                  <p className="small muted">Counts only if the condition is confirmed before its deadline; otherwise it is marked not triggered, not scored.</p>
                </div>
              );
            })}
          </section>
        )}

        <section className="card" data-testid="linked-predictions">
          <h2>Linked stock forecasts</h2>
          {stockPreds.length === 0 ? (
            <p className="muted">No locked stock forecast is linked to this event.</p>
          ) : (
            <ul className="plain">
              {stockPreds.slice(0, 12).map((p) => (
                <li key={p.prediction_id}>
                  <strong>{tick(p.security_id)}</strong> · <Link href={`/predictions/${p.prediction_id}`}>{label(TARGET_LABEL, p.target_row_id)}</Link>{" "}
                  <span className="badge">{label(STATUS_LABEL, p.status)}</span>
                  <div className="small muted">
                    {p.predicted_class ? label(CLASS_LABEL, p.predicted_class) : (p.abstain_reason ?? "—")} · published {etDateTime(p.published_at ?? null)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <h2>Analysis by security</h2>
      {selected.length === 0 && <p className="muted">No analysis published yet.</p>}
      <div className="cards g2">
        {selected.map((a) => {
          const ex = (a.market_explanation ?? {}) as { status?: string; observed_facts?: Stmt[]; unexplained?: Stmt[] };
          const hc = (a.historical_cases ?? null) as Analogues | null;
          const impact = (Array.isArray(a.impact) ? a.impact : []) as Impact[];
          const t = (s: Stmt) => (typeof s === "string" ? s : s.text);
          return (
            <article className="card" key={a.analysis_id} data-testid={`analysis-${a.security_id}`}>
              <div className="mrow">
                <h3>
                  {tick(a.security_id)} · v{a.analysis_version} <small className="muted">{a.analysis_kind}</small>
                </h3>
                <span className="small muted">{etDateTime(a.published_at ?? null)}</span>
              </div>
              <p className="small">Explanation status: {words(ex.status)}</p>
              <ul>
                {(ex.observed_facts ?? []).map((s, i) => (
                  <li key={`f${i}`}>{t(s)}</li>
                ))}
                {(ex.unexplained ?? []).map((s, i) => (
                  <li key={`u${i}`} className="muted">
                    {t(s)}
                  </li>
                ))}
              </ul>
              <ValuationRow explanation={a.market_explanation} />
              {hc && (
                <div data-testid={`analogues-${a.security_id}`}>
                  <h4>Historical analogues</h4>
                  <div className="small muted">
                    {hc.query_version} · target <code>{hc.target_id}</code> · match {Object.values(hc.match_keys ?? {}).map((k) => CATEGORY[k] ?? words(k)).join(" / ")}
                  </div>
                  {hc.insufficient ? (
                    <p className="notice">Not enough historical cases: n = {hc.n} (fewer than 8, after {(FALLBACK[hc.fallback_level ?? "none"] ?? "").toLowerCase()}); no median shown.</p>
                  ) : (
                    <dl className="kv small">
                      <dt>Similar cases</dt>
                      <dd>
                        n = {hc.n}
                        {hc.period ? ` · ${hc.period.start.slice(0, 10)} → ${hc.period.end.slice(0, 10)}` : ""}
                      </dd>
                      <dt>Median vs basket</dt>
                      <dd className="num">{pp(hc.median_relative_pp ?? null, 1)}</dd>
                      <dt>Interquartile range</dt>
                      <dd className="num">{hc.iqr_pp != null ? `${hc.iqr_pp.toFixed(1)}pp` : "—"}</dd>
                      <dt>Share positive</dt>
                      <dd className="num">{hc.hit_share_positive != null ? `${Math.round(hc.hit_share_positive * 100)}%` : "—"}</dd>
                    </dl>
                  )}
                  <p className="small">
                    <span className={`badge ${hc.fallback_applied ? "warn" : "ok"}`}>{FALLBACK[hc.fallback_level ?? "none"] ?? words(hc.fallback_level)}</span>{" "}
                    <span className="muted">Past cases only, never itself; reference, not a direction signal (D-38).</span>
                  </p>
                </div>
              )}
              {impact.length > 0 && (
                <div data-testid={`impact-${a.security_id}`}>
                  <h4>Cross-industry reading</h4>
                  <ul className="plain">
                    {impact.map((x, i) => {
                      const [txt, cls] = INTERP[x.interpretation ?? ""] ?? [words(x.interpretation), ""];
                      return (
                        <li key={i}>
                          <span className={`badge ${cls}`}>{txt}</span> {x.exposure}
                          <div className="small muted">
                            {words(x.industry_template)} template · channel {words(x.channel)} · direction {words(x.direction)}
                            {x.horizon ? ` · ${words(x.horizon)}` : ""}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
            </article>
          );
        })}
      </div>

      <h2>Analysis versions</h2>
      <div className="table-wrap">
        <table data-testid="versions-table">
          <thead>
            <tr>
              <th>Version</th>
              <th>Security</th>
              <th>Kind</th>
              <th>As of</th>
              <th>Published</th>
            </tr>
          </thead>
          <tbody>
            {versions.map((a) => (
              <tr key={a.analysis_id} className={selected.some((s) => s.analysis_id === a.analysis_id) ? "focus" : undefined}>
                <td>
                  <Link href={`/events/${event_id}?version=${a.analysis_version}`}>v{a.analysis_version}</Link>
                </td>
                <td>{tick(a.security_id)}</td>
                <td>{a.analysis_kind}</td>
                <td>{etDateTime(a.analysis_as_of)}</td>
                <td>{etDateTime(a.published_at ?? null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">Forecasts already issued keep citing the analysis version locked at the time.</p>
    </main>
  );
}
