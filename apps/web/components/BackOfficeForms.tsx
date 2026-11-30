"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { AUDIENCE_LABEL, CAUSE_LABEL, FOLLOW_UP_LABEL } from "@/lib/data/backoffice-types";

// Back office forms (DP 3.10, 3.11). Each posts to one route; the database function decides whether it is allowed
// (role, passing slices, own access, note rules) and its message is shown as is.
async function post(url: string, payload: unknown): Promise<string | null> {
  const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload) });
  if (r.ok) return null;
  return ((await r.json()).error?.message as string) ?? "失败";
}

function Result({ err, ok, testId }: { err: string | null; ok: string | null; testId: string }) {
  if (err)
    return (
      <small className="error" role="alert" data-testid={`${testId}-error`}>
        {err}
      </small>
    );
  if (ok)
    return (
      <small role="status" data-testid={`${testId}-ok`}>
        {ok}
      </small>
    );
  return null;
}

export function TagForm({ itemId }: { itemId: string }) {
  const router = useRouter();
  const [cause, setCause] = useState("news_missed");
  const [follow, setFollow] = useState("none");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const id = `tag-${itemId}`;
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setOk(null);
    const m = await post(`/api/admin/reviews/${itemId}/tag`, { cause, follow_up: follow, note });
    if (m) setErr(m);
    else {
      setOk("已标记");
      setNote("");
    }
    router.refresh();
  }
  return (
    <form onSubmit={go} className="row" style={{ gap: "0.4rem", alignItems: "center", flexWrap: "wrap" }} data-testid={`${id}-form`}>
      <label>
        原因{" "}
        <select value={cause} onChange={(e) => setCause(e.target.value)} data-testid={`${id}-cause`}>
          {Object.entries(CAUSE_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <label>
        后续{" "}
        <select value={follow} onChange={(e) => setFollow(e.target.value)} data-testid={`${id}-follow`}>
          {Object.entries(FOLLOW_UP_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <input aria-label="说明" placeholder={cause === "other" ? "说明（必填）" : "说明（可选）"} value={note} onChange={(e) => setNote(e.target.value)} data-testid={`${id}-note`} />
      <button type="submit" className="small" data-testid={id}>
        标记原因
      </button>
      <Result err={err} ok={ok} testId={id} />
    </form>
  );
}

export function InviteForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("viewer");
  const [audience, setAudience] = useState("selected_v1");
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setOk(null);
    const m = await post("/api/admin/access/invitations", { email, app_role: role, audience: role === "viewer" ? audience : "internal" });
    if (m) setErr(m);
    else {
      setOk(`已创建邀请：${email}`);
      setEmail("");
    }
    router.refresh();
  }
  return (
    <form onSubmit={go} className="filters" data-testid="invite-form">
      <label>
        邮箱 <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} data-testid="invite-email" />
      </label>
      <label>
        角色{" "}
        <select value={role} onChange={(e) => setRole(e.target.value)} data-testid="invite-role">
          {["viewer", "researcher", "reviewer", "admin"].map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      </label>
      {role === "viewer" && (
        <label>
          可见层级{" "}
          <select value={audience} onChange={(e) => setAudience(e.target.value)} data-testid="invite-audience">
            {["selected_v1", "selected_v2", "selected_v3"].map((a) => (
              <option key={a} value={a}>
                {AUDIENCE_LABEL[a]}
              </option>
            ))}
          </select>
        </label>
      )}
      <button type="submit" data-testid="invite-submit">
        邀请
      </button>
      <Result err={err} ok={ok} testId="invite" />
    </form>
  );
}

export function AccessForm({ userId, role, audience }: { userId: string; role: string; audience: string }) {
  const router = useRouter();
  const [r, setR] = useState(role === "none" ? "viewer" : role);
  const [a, setA] = useState(audience === "internal" ? "selected_v1" : audience);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const id = `access-${userId}`;
  async function go(action: "change" | "revoke") {
    setErr(null);
    const m = await post(`/api/admin/access/users/${encodeURIComponent(userId)}`, { action, app_role: r, audience: r === "viewer" ? a : "internal", reason });
    if (m) setErr(m);
    else setReason("");
    router.refresh();
  }
  return (
    <form onSubmit={(e) => (e.preventDefault(), go("change"))} className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }} data-testid={`${id}-form`}>
      <select aria-label="角色" value={r} onChange={(e) => setR(e.target.value)} data-testid={`${id}-role`}>
        {["viewer", "researcher", "reviewer", "admin"].map((x) => (
          <option key={x}>{x}</option>
        ))}
      </select>
      {r === "viewer" && (
        <select aria-label="可见层级" value={a} onChange={(e) => setA(e.target.value)} data-testid={`${id}-audience`}>
          {["selected_v1", "selected_v2", "selected_v3"].map((x) => (
            <option key={x} value={x}>
              {x}
            </option>
          ))}
        </select>
      )}
      <input aria-label="原因" placeholder="原因（必填）" required value={reason} onChange={(e) => setReason(e.target.value)} data-testid={`${id}-reason`} />
      <button type="submit" className="small" data-testid={`${id}-change`}>
        修改
      </button>
      <button type="button" className="small danger" onClick={() => go("revoke")} data-testid={`${id}-revoke`}>
        撤销
      </button>
      <Result err={err} ok={null} testId={id} />
    </form>
  );
}

export function AudienceForm({ deploymentId, sliced, passing, current }: { deploymentId: string; sliced: boolean; passing: string[]; current: string[] }) {
  const router = useRouter();
  const [audience, setAudience] = useState("internal");
  const [chosen, setChosen] = useState<string[]>(current);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const id = `audience-${deploymentId}`;
  const options = [...new Set([...passing, ...current])].sort();
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    const m = await post(`/api/admin/deployments/${deploymentId}/audience`, { audience, slices: audience === "internal" ? [] : chosen, note });
    if (m) setErr(m);
    else setNote("");
    router.refresh();
  }
  return (
    <form onSubmit={go} data-testid={`${id}-form`}>
      <label>
        可见层级{" "}
        <select value={audience} onChange={(e) => setAudience(e.target.value)} data-testid={`${id}-level`}>
          {["internal", "selected_v1", "selected_v2", "selected_v3"].map((a) => (
            <option key={a} value={a}>
              {AUDIENCE_LABEL[a]}
            </option>
          ))}
        </select>
      </label>
      {sliced && audience !== "internal" && (
        <fieldset data-testid={`${id}-slices`}>
          <legend>开放的切片（证券 × 时段 × 有无新闻；只能选评估通过的）</legend>
          {options.length === 0 && <span className="muted">没有通过的切片</span>}
          {options.map((s) => (
            <label key={s} style={{ display: "block" }}>
              <input
                type="checkbox"
                checked={chosen.includes(s)}
                onChange={(e) => setChosen(e.target.checked ? [...chosen, s] : chosen.filter((x) => x !== s))}
                data-testid={`${id}-slice-${s}`}
              />{" "}
              {s}
              {!passing.includes(s) && <span className="muted">（最近评估未通过）</span>}
            </label>
          ))}
        </fieldset>
      )}
      <input aria-label="说明" placeholder="说明（必填）" required value={note} onChange={(e) => setNote(e.target.value)} data-testid={`${id}-note`} style={{ minWidth: "12rem" }} />{" "}
      <button type="submit" className="small" data-testid={id}>
        设定层级
      </button>{" "}
      <Result err={err} ok={null} testId={id} />
    </form>
  );
}
