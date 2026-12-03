"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { RUN_TARGETS } from "@/lib/data/types";
import { TARGET_LABEL } from "@/lib/format";

/** Operations run panel (DP 2.08): securities, targets, mode. Viewers get live + reuse only (DC §6). */
export function RunPanel({ securities, canReplay }: { securities: { security_id: string; ticker: string }[]; canReplay: boolean }) {
  const router = useRouter();
  const [secs, setSecs] = useState<string[]>(securities.slice(0, 1).map((s) => s.security_id));
  const [tgts, setTgts] = useState<string[]>(["regular_60m", "regular_60m_move"]);
  const [mode, setMode] = useState("live");
  const [asOf, setAsOf] = useState("");
  const [reuse, setReuse] = useState("reuse_if_unchanged");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (xs: string[], x: string) => (xs.includes(x) ? xs.filter((y) => y !== x) : [...xs, x]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const r = await fetch("/api/pipeline-runs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          security_ids: secs,
          target_ids: tgts,
          mode,
          reuse_policy: reuse,
          as_of: mode === "live" ? null : asOf ? new Date(asOf).toISOString() : null,
        }),
      });
      const b = await r.json();
      if (!r.ok) throw new Error(b.error?.message ?? "Submit failed");
      router.push(`/ops/run/${b.pipeline_run_id}`);
    } catch (x) {
      setErr(x instanceof Error ? x.message : "Submit failed");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="panel" data-testid="run-panel">
      <fieldset>
        <legend>Securities</legend>
        {securities.map((s) => (
          <label key={s.security_id}>
            <input type="checkbox" checked={secs.includes(s.security_id)} onChange={() => setSecs(toggle(secs, s.security_id))} />{" "}
            {s.ticker}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Targets</legend>
        {RUN_TARGETS.map((t) => (
          <label key={t}>
            <input type="checkbox" checked={tgts.includes(t)} onChange={() => setTgts(toggle(tgts, t))} /> {TARGET_LABEL[t]}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Mode</legend>
        <label>
          <input type="radio" name="mode" checked={mode === "live"} onChange={() => setMode("live")} /> Live (live)
        </label>
        <label title={canReplay ? "" : "Requires the researcher role"}>
          <input type="radio" name="mode" disabled={!canReplay} checked={mode === "replay"} onChange={() => setMode("replay")} /> Replay (replay)
        </label>
        <label title={canReplay ? "" : "Requires the researcher role"}>
          <input type="radio" name="mode" disabled={!canReplay} checked={mode === "dry_run"} onChange={() => setMode("dry_run")} /> Dry run (dry_run, writes no predictions)
        </label>
        {mode !== "live" && (
          <label>
            as_of (local time) <input type="datetime-local" value={asOf} onChange={(e) => setAsOf(e.target.value)} required />
          </label>
        )}
        <label title={canReplay ? "" : "Requires the researcher role"}>
          <input
            type="checkbox"
            disabled={!canReplay}
            checked={reuse === "force_recompute"}
            onChange={(e) => setReuse(e.target.checked ? "force_recompute" : "reuse_if_unchanged")}
          />{" "}
          Force recompute (force_recompute, makes a separate on-demand prediction)
        </label>
      </fieldset>
      {err && <p className="error" role="alert">{err}</p>}
      <button type="submit" disabled={busy || secs.length === 0 || tgts.length === 0} data-testid="run-submit">
        {busy ? "Submitting…" : "Run"}
      </button>
    </form>
  );
}
