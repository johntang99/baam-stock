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
    if (!r.ok) return setErr(String((r.data.error as { message?: string })?.message ?? "提交失败"));
    router.push(`/ops/onboarding/${r.data.onboarding_id}`);
  }
  return (
    <form className="panel row" onSubmit={submit} data-testid="new-onboarding">
      <label>
        代码 <input value={ticker} onChange={(e) => setTicker(e.target.value)} required placeholder="TSM" aria-label="代码" />
      </label>
      <label>
        目标层级{" "}
        <select value={tier} onChange={(e) => setTier(e.target.value)} aria-label="目标层级">
          {ONBOARDING_TIERS.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
      </label>
      <button type="submit">新建接入</button>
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
    setMsg(r.ok ? `完成：${r.data.result ?? action}` : String((r.data.error as { message?: string })?.message ?? "失败"));
    router.refresh();
  }
  const closed = ["rejected", "active"].includes(stage);
  return (
    <section className="panel" data-testid="onboarding-actions">
      <div className="row">
        {stage !== "blocked" && !closed && (
          <button type="button" onClick={() => act("advance")} data-testid="advance">
            执行并推进
          </button>
        )}
        {stage === "blocked" && (
          <button type="button" onClick={() => act("unblock")} data-testid="unblock">
            解除阻塞（回到原阶段）
          </button>
        )}
      </div>
      <label>
        原因（阻塞、拒绝、豁免时必填）
        <input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="原因" style={{ width: "100%" }} />
      </label>
      <div className="row">
        {!closed && stage !== "blocked" && (
          <button type="button" className="small danger" disabled={!reason.trim()} onClick={() => act("block", { reason })}>
            标记阻塞
          </button>
        )}
        {!closed && (
          <button type="button" className="small danger" disabled={!reason.trim()} onClick={() => act("reject", { reason })}>
            拒绝接入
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
              admin 豁免：{f.label}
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
    if (!r.ok) return setErr(String((r.data.error as { message?: string })?.message ?? "审核失败"));
    router.refresh();
  }
  return (
    <section className="card" data-testid="profile-review">
      <h3>档案草稿审核</h3>
      {draft.note ? <p className="muted">{String(draft.note)}</p> : null}
      <table>
        <thead>
          <tr>
            <th>类别</th>
            <th>内容</th>
            <th>原文引用</th>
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
          行业模板{" "}
          <select value={tpl} onChange={(e) => setTpl(e.target.value)} aria-label="行业模板">
            {["semiconductor", "bank", "biotech", "generic"].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label>
          关键指标（逗号分隔）
          <input value={metrics} onChange={(e) => setMetrics(e.target.value)} aria-label="关键指标" style={{ width: "100%" }} />
        </label>
        <label>
          公司 IR RSS（可选）
          <input value={ir} onChange={(e) => setIr(e.target.value)} aria-label="IR RSS" style={{ width: "100%" }} />
        </label>
        {err && <p className="error">{err}</p>}
        <button type="button" onClick={approve} data-testid="approve-profile">
          审核通过并生成档案版本
        </button>
      </div>
    </section>
  );
}
