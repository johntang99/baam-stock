"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

// One lifecycle action with an optional note (approval note / reason). The server function decides whether it is
// allowed (role, gate, shadow minimum, four eyes) and its message is shown as is.
export function ActionForm({
  url,
  label,
  testId,
  noteLabel,
  needNote,
  extra,
  danger,
}: {
  url: string;
  label: string;
  testId: string;
  noteLabel?: string;
  needNote?: boolean;
  extra?: Record<string, string>;
  danger?: boolean;
}) {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const r = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...extra, note, reason: note }),
    });
    setBusy(false);
    if (!r.ok) setErr(((await r.json()).error?.message as string) ?? "Failed");
    else setNote("");
    router.refresh();
  }
  return (
    <form onSubmit={go} className="row" style={{ display: "inline-flex", gap: "0.4rem", alignItems: "center" }} data-testid={`${testId}-form`}>
      {noteLabel && (
        <input
          aria-label={noteLabel}
          placeholder={noteLabel}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          data-testid={`${testId}-note`}
          required={needNote}
          style={{ minWidth: "12rem" }}
        />
      )}
      <button type="submit" className={`small${danger ? " danger" : ""}`} disabled={busy} data-testid={testId}>
        {label}
      </button>
      {err && (
        <small className="error" role="alert" data-testid={`${testId}-error`}>
          {err}
        </small>
      )}
    </form>
  );
}

export function TrainForm({ datasets, recipes }: { datasets: string[]; recipes: readonly string[] }) {
  const [ds, setDs] = useState(datasets[0] ?? "");
  const [recipe, setRecipe] = useState(recipes[0]);
  const [msg, setMsg] = useState<string | null>(null);
  async function go(e: React.FormEvent) {
    e.preventDefault();
    const r = await fetch("/api/admin/training-runs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ dataset_version_id: ds, recipe }),
    });
    const j = await r.json();
    setMsg(r.ok ? `Queued ${j.job_id}${j.created ? "" : " (same request within the same minute)"}` : (j.error?.message ?? "Failed"));
  }
  return (
    <form onSubmit={go} className="filters" data-testid="train-form">
      <label>
        Dataset{" "}
        <select value={ds} onChange={(e) => setDs(e.target.value)} data-testid="train-dataset">
          {datasets.map((d) => (
            <option key={d}>{d}</option>
          ))}
        </select>
      </label>
      <label>
        Recipe{" "}
        <select value={recipe} onChange={(e) => setRecipe(e.target.value)} data-testid="train-recipe">
          {recipes.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      </label>
      <button type="submit" data-testid="train-submit">
        Train manually (enqueue)
      </button>
      {msg && (
        <span role="status" data-testid="train-msg">
          {msg}
        </span>
      )}
    </form>
  );
}
