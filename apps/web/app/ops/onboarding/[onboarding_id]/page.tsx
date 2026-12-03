import Link from "next/link";
import { notFound } from "next/navigation";

import { OnboardingActions, ProfileReview } from "@/components/OnboardingForms";
import { attempt, Failed } from "@/components/States";
import { ONBOARDING_STAGES, ROLE_RANK } from "@/lib/data/types";
import { etDateTime, STAGE_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";


export const dynamic = "force-dynamic";

interface Item {
  item: string;
  label?: string;
  stage?: string;
  status: string;
  evidence?: string | null;
  detail?: Record<string, unknown>;
}

const STATUS: Record<string, string> = { todo: "To do", done: "Done", failed: "Failed", waived: "Waived" };
const GATES: [string, string, number][] = [
  ["years", "Years of minute data", 3],
  ["coverage_pct", "Coverage %", 95],
  ["qualifying_quote_pct", "Qualifying quote rate %", 95],
  ["sync_success_pct", "Sync success rate %", 95],
  ["news_time_known_pct", "News timestamp precision known %", 90],
];

type Detail = Record<string, unknown>;
const d = (items: Item[], name: string): Detail => (items.find((i) => i.item === name)?.detail ?? {}) as Detail;
const n3 = (x: unknown) => (typeof x === "number" ? x.toFixed(4) : "—");

/** Stages 6-8 (DP 3.08-3.09; AC-33): training pool, models, per-company score, shadow progress, company offset, approval. */
function ModelStages({ items, policy }: { items: Item[]; policy: string }) {
  const ds = d(items, "dataset");
  const ev = d(items, "model_eval");
  const sh = d(items, "shadow_days");
  const ap = d(items, "approval");
  if (ds.not_applicable) return <p className="muted" data-testid="model-stages">{String(ds.not_applicable)}</p>;
  if (!ds.dataset_version_id && !ev.models) return <p className="muted" data-testid="model-stages">Once data validation passes, step ⑥ adds the new company to the training pool.</p>;
  const models = (ev.models ?? {}) as Record<string, string>;
  const score = (ap.company_score ?? ev.company_score ?? null) as Detail | null;
  const offset = { ...((ev.company_offset ?? {}) as Detail), ...((ap.company_offset ?? {}) as Detail) };
  const sessions = Number(sh.sessions ?? 0);
  const needed = Number(sh.needed ?? 20);
  return (
    <div data-testid="model-stages">
      <dl className="kv">
        <dt>Training dataset</dt>
        <dd data-testid="onb-dataset">
          {ds.dataset_version_id ? <Link href={`/admin/datasets/${String(ds.dataset_version_id)}`}>{String(ds.dataset_version_id)}</Link> : "—"}
          {Array.isArray(ds.pool) ? ` · pool ${(ds.pool as string[]).join(", ")}` : ""}
          {ds.n_rows_new_security !== undefined ? ` · new company ${String(ds.n_rows_new_security)} rows` : ""}
        </dd>
        <dt>Parameter policy</dt>
        <dd data-testid="onb-policy">{policy === "market_sector_only" ? "Market + sector parameters (market_sector_only)" : "Company offset enabled (company_offset_candidate)"}</dd>
        <dt>Models</dt>
        <dd data-testid="onb-models">
          {models.market_sector && (
            <>
              Market + sector layers <Link href={`/admin/models?a=${String(ev.comparator ?? "")}&b=${models.market_sector}`}>{models.market_sector}</Link>
            </>
          )}
          {models.market_sector_company && (
            <>
              {" · "}company offset candidate <Link href={`/admin/models?a=${models.market_sector}&b=${models.market_sector_company}`}>{models.market_sector_company}</Link>
            </>
          )}
          {ev.comparator ? ` · comparator (live) ${String(ev.comparator)}` : ""}
        </dd>
        <dt>Holdout evaluation</dt>
        <dd data-testid="onb-holdout">
          {ev.holdout_evaluation_id ? <Link href={`/admin/evaluations/${String(ev.holdout_evaluation_id)}`}>{String(ev.holdout_evaluation_id)}</Link> : "—"}
          {ev.gate_result ? ` · ${ev.gate_result === "pass" ? "Pass" : "Fail"}` : ""}
        </dd>
        <dt>Company score</dt>
        <dd data-testid="onb-company-score">
          {score
            ? `n = ${String(score.n)} · Brier candidate ${n3(score.brier_candidate)} / live ${n3(score.brier_comparator)} · paired diff ${n3(score.brier_paired_diff)}`
            : "—"}
        </dd>
        <dt>Shadow (this company)</dt>
        <dd data-testid="onb-shadow">
          {sessions} / {needed} trading days{sessions < needed ? " · not yet complete, cannot submit for approval" : " · complete"}
        </dd>
        <dt>Company offset</dt>
        <dd data-testid="onb-offset">
          {offset.enabled === true
            ? "Enabled: improved in both holdout and shadow (D-36)"
            : offset.enabled === false
              ? `Not enabled: ${Array.isArray(offset.failed_conditions) && offset.failed_conditions.length ? (offset.failed_conditions as string[]).join(", ") : "did not pass D-36"}`
              : "Candidate: enabled only once both holdout and shadow improve (D-36)"}
        </dd>
        <dt>Approval</dt>
        <dd data-testid="onb-approval">
          {ap.deployment_id
            ? `Live · ${String(ap.submitted_model_version_id)} · approved by ${String(ap.approved_by ?? "—")} · ${String(ap.deployment_id)}`
            : ap.submitted_model_version_id
              ? (
                  <>
                    Submitted {String(ap.submitted_model_version_id)} ({String(ap.submitted_by ?? "")}) · waiting for a reviewer · <Link href="/admin/approvals">Approvals page</Link>
                  </>
                )
              : "Submitted automatically after 20 shadow trading days and a passed gate; approved by another reviewer"}
        </dd>
      </dl>
    </div>
  );
}

// One onboarding request: stage track, checklist, backfill report vs D-35, profile review, actions, audit.
export default async function OnboardingDetail({
  params,
  searchParams,
}: {
  params: Promise<{ onboarding_id: string }>;
  searchParams: SearchParams;
}) {
  const { onboarding_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const r = await attempt(() => db.onboarding(onboarding_id));
  if (!r.ok) return <Failed error={r.error} retry={`/ops/onboarding/${onboarding_id}`} />;
  if (!r.data) notFound();
  const { request: o, audit } = r.data;
  const items = o.checklist as unknown as Item[];
  const rep = (o.backfill_report ?? null) as Record<string, number | boolean | null> | null;
  const profileItem = items.find((i) => i.item === "profile");
  const draft = profileItem?.detail?.draft as Record<string, unknown> | undefined;
  const cur = (ONBOARDING_STAGES as readonly string[]).indexOf(o.stage);
  return (
    <main>
      <p>
        <Link href="/ops/onboarding">← Onboarding list</Link>
      </p>
      <h1>
        {o.ticker} <small className="muted">{o.onboarding_id}</small>
      </h1>
      <p className="row">
        <span className="badge" data-testid="onboarding-stage">
          {STAGE_LABEL[o.stage] ?? o.stage}
        </span>
        <span className="muted">
          CIK {o.cik ?? "—"} · {o.primary_exchange ?? "—"} · target {o.target_tier} · {o.param_policy}
        </span>
      </p>
      {o.blocked_reason && (
        <p className="state failed" role="alert" data-testid="blocked-reason">
          Blocked: {o.blocked_reason}
        </p>
      )}
      <ol className="row" style={{ listStyle: "none", padding: 0 }} aria-label="Stages">
        {ONBOARDING_STAGES.map((s, i) => (
          <li key={s} className={`badge ${i < cur ? "ok" : i === cur ? "warn" : ""}`}>
            {STAGE_LABEL[s]}
          </li>
        ))}
      </ol>
      {o.stage === "profile_review" && profileItem?.status !== "done" && draft && <ProfileReview id={o.onboarding_id} draft={draft} />}
      <OnboardingActions
        id={o.onboarding_id}
        stage={o.stage}
        failedItems={items.filter((i) => i.status === "failed").map((i) => ({ item: i.item, label: i.label ?? i.item }))}
        isAdmin={ROLE_RANK[viewer.role] >= ROLE_RANK.admin}
      />
      <h2>Checklist</h2>
      <div className="table-wrap">
        <table data-testid="checklist">
          <thead>
            <tr>
              <th>Item</th>
              <th>Stage</th>
              <th>Status</th>
              <th>Evidence</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={4} className="muted">
                  The checklist is created after the first step runs.
                </td>
              </tr>
            ) : (
              items.map((i) => (
                <tr key={i.item} data-testid={`item-${i.item}`} data-status={i.status}>
                  <td>{i.label ?? i.item}</td>
                  <td>{STAGE_LABEL[i.stage ?? ""] ?? i.stage}</td>
                  <td>
                    <span className={`badge ${i.status === "done" ? "ok" : i.status === "failed" ? "bad" : i.status === "waived" ? "warn" : ""}`}>
                      {STATUS[i.status] ?? i.status}
                    </span>
                  </td>
                  <td className="muted">{i.evidence ?? ""}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      <h2>Training, shadow and approval (⑥–⑧)</h2>
      <ModelStages items={items} policy={String(o.param_policy)} />
      <h2>Backfill report</h2>
      {rep ? (
        <div className="table-wrap">
          <table data-testid="backfill-report">
            <thead>
              <tr>
                <th>Metric</th>
                <th>Value</th>
                <th>Gate (D-35)</th>
              </tr>
            </thead>
            <tbody>
              {GATES.map(([k, label, min]) => {
                const v = rep[k] as number | null | undefined;
                const below = v === null || v === undefined || v < min;
                return (
                  <tr key={k}>
                    <td>{label}</td>
                    <td className={below ? "error" : ""}>{v ?? "—"}</td>
                    <td>≥ {min}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {rep.synthetic ? <p className="muted">Synthetic data (fictional): the real backfill waits for the market data vendor (D-13).</p> : null}
        </div>
      ) : (
        <p className="muted">Not backfilled yet.</p>
      )}
      <h2>Audit log</h2>
      <ul data-testid="audit">
        {audit.map((a) => (
          <li key={a.audit_id}>
            {etDateTime(a.at)} · {a.action} · {a.actor}
            {a.item ? ` · ${a.item}` : ""}
            {a.from_stage || a.to_stage ? ` · ${a.from_stage ?? "—"} → ${a.to_stage ?? "—"}` : ""}
            {a.reason ? ` · reason: ${a.reason}` : ""}
          </li>
        ))}
      </ul>
    </main>
  );
}
