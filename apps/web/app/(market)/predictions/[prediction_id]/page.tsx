import Link from "next/link";
import { notFound } from "next/navigation";

import { attempt, Failed } from "@/components/States";
import { DisplayState } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, pp, STATUS_LABEL, TARGET_LABEL, TRACK_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Prediction detail (DC §6 GET /api/predictions/{id}): locked inputs and every settlement version.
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
  return (
    <main>
      <h1>
        {TARGET_LABEL[p.target_row_id] ?? (t ? `${label(TRACK_LABEL, t.track)} · ${label(TARGET_LABEL, t.target_id)}` : p.target_row_id)} <small className="muted">{p.prediction_id}</small>
      </h1>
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
      <section className={v?.display_state === "superseded" ? "card superseded" : "card"}>
        <dl className="kv">
          <dt>Display</dt>
          <dd>
            <DisplayState v={v} />
          </dd>
          <dt>Security</dt>
          <dd>{p.security_id}</dd>
          <dt>Status</dt>
          <dd>
            {label(STATUS_LABEL, p.status)}
            {p.abstain_reason ? ` (${p.abstain_reason})` : ""}
          </dd>
          <dt>Published / window end</dt>
          <dd>
            {etDateTime(p.published_at ?? null)} → {etDateTime(p.target_end_at ?? null)}
          </dd>
          <dt>Sampling</dt>
          <dd>
            {p.sampling_rule} · {p.is_primary ? "Primary score" : "Not primary score"} · {p.display_tier}
          </dd>
          {probs && (
            <>
              <dt>Probabilities</dt>
              <dd>
                {Object.entries(probs)
                  .map(([k, v]) => `${label(CLASS_LABEL, k)} ${(v * 100).toFixed(0)}%`)
                  .join(" · ")}
              </dd>
            </>
          )}
        </dl>
      </section>
      {t && t.track !== "stock_reaction" && (
        <section className="card" data-testid="event-question" style={{ marginTop: "0.6rem" }}>
          <h2 style={{ marginTop: 0 }}>{label(TRACK_LABEL, t.track)}</h2>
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
      <h2>Locked inputs</h2>
      <pre className="card" style={{ overflowX: "auto" }}>
        {JSON.stringify(p.locked, null, 2)}
      </pre>
      <h2>Settlement versions</h2>
      {settlements.length === 0 ? (
        <p className="muted">Not settled yet.</p>
      ) : (
        <ul>
          {settlements.map((s) => (
            <li key={s.settlement_id}>
              v{s.settlement_version}
              {s.is_reporting_version ? " (reporting version)" : ""}:{" "}
              {s.outcome_class
                ? label(CLASS_LABEL, s.outcome_class)
                : s.triggered === false
                  ? "Not triggered"
                  : (s.invalid_reason ?? "—")}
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
    </main>
  );
}
