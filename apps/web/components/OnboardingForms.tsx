"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ONBOARDING_TIERS } from "@/lib/data/types";

async function post(url: string, body: unknown): Promise<{ ok: boolean; data: Record<string, unknown> }> {
  const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  return { ok: r.ok, data: await r.json() };
}

export function NewOnboarding() {
  const router = useRouter();
  const [ticker, setTicker] = useState("");
  const [tier, setTier] = useState("batch2");
  const [err, setErr] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    const r = await post("/api/ops/onboarding", { ticker, target_tier: tier });
    if (!r.ok) return setErr(String((r.data.error as { message?: string })?.message ?? "Submit failed"));
    router.push(`/ops/onboarding/${r.data.onboarding_id}`);
  }
  return (
    <form className="panel row" onSubmit={submit} data-testid="new-onboarding">
      <label>
        Ticker <input value={ticker} onChange={(e) => setTicker(e.target.value)} required placeholder="TSM" aria-label="Ticker" />
      </label>
      <label>
        Target tier{" "}
        <select value={tier} onChange={(e) => setTier(e.target.value)} aria-label="Target tier">
          {ONBOARDING_TIERS.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
      </label>
      <button type="submit">Start onboarding</button>
      {err && <span className="error" role="alert">{err}</span>}
    </form>
  );
}

/** Advance / block / unblock / reject, and admin waivers of failed items (DC §6; roles checked in the DB). */
export function OnboardingActions({
  id,
  stage,
  failedItems,
  isAdmin,
}: {
  id: string;
  stage: string;
  failedItems: { item: string; label: string }[];
  isAdmin: boolean;
}) {
  const router = useRouter();
  const [msg, setMsg] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  async function act(action: string, body: unknown = {}) {
    setMsg(null);
    const r = await post(`/api/ops/onboarding/${id}/${action}`, body);
    setMsg(r.ok ? `Done: ${r.data.result ?? action}` : String((r.data.error as { message?: string })?.message ?? "Failed"));
    router.refresh();
  }
  const closed = ["rejected", "active"].includes(stage);
  return (
    <section className="panel" data-testid="onboarding-actions">
      <div className="row">
        {stage !== "blocked" && !closed && (
          <button type="button" onClick={() => act("advance")} data-testid="advance">
            Run and advance
          </button>
        )}
        {stage === "blocked" && (
          <button type="button" onClick={() => act("unblock")} data-testid="unblock">
            Unblock (return to previous stage)
          </button>
        )}
      </div>
      <label>
        Reason (required to block, reject or waive)
        <input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason" style={{ width: "100%" }} />
      </label>
      <div className="row">
        {!closed && stage !== "blocked" && (
          <button type="button" className="small danger" disabled={!reason.trim()} onClick={() => act("block", { reason })}>
            Mark blocked
          </button>
        )}
        {!closed && (
          <button type="button" className="small danger" disabled={!reason.trim()} onClick={() => act("reject", { reason })}>
            Reject onboarding
          </button>
        )}
        {isAdmin &&
          failedItems.map((f) => (
            <button
              key={f.item}
              type="button"
              className="small"
              disabled={!reason.trim()}
              onClick={() => act("waive-item", { item: f.item, reason })}
              data-testid={`waive-${f.item}`}
            >
              Admin waiver: {f.label}
            </button>
          ))}
      </div>
      {msg && <p data-testid="action-result">{msg}</p>}
    </section>
  );
}

/** Stage 2: the reviewer checks the drafted items (each with its quote) and approves an edited profile. */
export function ProfileReview({ id, draft }: { id: string; draft: Record<string, unknown> }) {
  const router = useRouter();
  const profile = (draft.profile ?? {}) as Record<string, unknown>;
  const [metrics, setMetrics] = useState(((profile.key_metrics as string[]) ?? []).join(", "));
  const [tpl, setTpl] = useState(String(profile.industry_template ?? "generic"));
  const [ir, setIr] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const drafted = (draft.items ?? []) as { field: string; value: string; quote: string }[];
  async function approve() {
    const official = { ...((profile.official_sources as Record<string, unknown>) ?? {}), ...(ir.trim() ? { company_ir: [ir.trim()] } : {}) };
    const body = {
      profile: {
        ...profile,
        industry_template: tpl,
        key_metrics: metrics.split(",").map((m) => m.trim()).filter(Boolean),
        official_sources: official,
      },
    };
    const r = await post(`/api/ops/onboarding/${id}/approve-profile`, body);
    if (!r.ok) return setErr(String((r.data.error as { message?: string })?.message ?? "Review failed"));
    router.refresh();
  }
  return (
    <section className="card" data-testid="profile-review">
      <h3>Profile draft review</h3>
      {draft.note ? <p className="muted">{String(draft.note)}</p> : null}
      <table>
        <thead>
          <tr>
            <th>Field</th>
            <th>Value</th>
            <th>Source quote</th>
          </tr>
        </thead>
        <tbody>
          {drafted.map((d, i) => (
            <tr key={i}>
              <td>{d.field}</td>
              <td>{d.value}</td>
              <td className="muted">“{d.quote}”</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="panel">
        <label>
          Industry template{" "}
          <select value={tpl} onChange={(e) => setTpl(e.target.value)} aria-label="Industry template">
            {["semiconductor", "bank", "biotech", "generic"].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label>
          Key metrics (comma-separated)
          <input value={metrics} onChange={(e) => setMetrics(e.target.value)} aria-label="Key metrics" style={{ width: "100%" }} />
        </label>
        <label>
          Company IR RSS (optional)
          <input value={ir} onChange={(e) => setIr(e.target.value)} aria-label="IR RSS" style={{ width: "100%" }} />
        </label>
        {err && <p className="error">{err}</p>}
        <button type="button" onClick={approve} data-testid="approve-profile">
          Approve and create profile version
        </button>
      </div>
    </section>
  );
}
