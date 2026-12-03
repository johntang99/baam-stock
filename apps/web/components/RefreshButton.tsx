"use client";

import { useState } from "react";

export function RefreshButton({ securityId }: { securityId: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true);
    try {
      const r = await fetch(`/api/securities/${securityId}/refresh`, { method: "POST" });
      const b = await r.json();
      setMsg(r.status === 202 ? "Refresh queued" : r.ok ? "Snapshot still valid; no refresh needed" : (b.error?.message ?? "Refresh failed"));
    } catch {
      setMsg("Refresh failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <span>
      <button type="button" onClick={go} disabled={busy} className="small">
        Refresh
      </button>
      {msg && <small className="muted"> {msg}</small>}
    </span>
  );
}
