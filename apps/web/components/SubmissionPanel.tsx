"use client";

import type { UserSubmissions } from "contracts";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { CATEGORIES, CATEGORY_LABEL } from "@/lib/collection";
import { CHECK_LABEL, continuable, isTerminal, SUBMISSION_STATUS_LABEL } from "@/lib/submissions";

const GOOD = new Set(["verified_primary", "media_level"]);
const BAD = new Set(["rejected_restricted", "fetch_failed"]);
const lbl = (m: Record<string, string>, k: string) => m[k] ?? k;

// ① Collection · user-supplied information (DP 2.29; D-47, D-48): add a link or text with categories, watch the verification, then
// "Continue analysis →" starts an incremental supplement run. Polls while a submission is still being verified.
export function SubmissionPanel({ securityId, ticker, initial }: { securityId: string; ticker: string; initial: UserSubmissions[] }) {
  const router = useRouter();
  const [subs, setSubs] = useState<UserSubmissions[]>(initial);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<"link" | "text">("link");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [cats, setCats] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [force, setForce] = useState(false);

  const reload = useCallback(async () => {
    const r = await fetch(`/api/securities/${securityId}/submissions`, { cache: "no-store" });
    if (r.ok) setSubs(await r.json());
  }, [securityId]);

  const pending = subs.some((s) => !isTerminal(s.status));
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(reload, 700);
    return () => clearInterval(t);
  }, [pending, reload]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const body = kind === "link" ? { input_kind: "link", url: url.trim(), user_categories: cats, user_note: note || null } : { input_kind: "text", text, user_categories: cats, user_note: note || null };
      const r = await fetch(`/api/securities/${securityId}/submissions`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error?.message ?? `HTTP ${r.status}`);
      setMsg(j.created ? "Submitted; the system is verifying it." : "You already submitted this; showing the original submission.");
      setUrl("");
      setText("");
      setNote("");
      setCats([]);
      await reload();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
    } finally {
      setBusy(false);
    }
  }

  async function continueAnalysis() {
    setBusy(true);
    setErr(null);
    try {
      const r = await fetch("/api/pipeline-runs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ mode: "supplement", security_id: securityId, submission_ids: picked, force }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error?.message ?? `HTTP ${r.status}`);
      router.push(`/stock/${ticker}/supplement/${j.pipeline_run_id}`);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
      setBusy(false);
    }
  }

  const ok = (s: UserSubmissions) => continuable(s, force).ok;
  const chosen = subs.filter((s) => picked.includes(s.submission_id));
  const canGo = chosen.length > 0 && chosen.every(ok);

  return (
    <section className="card" data-testid="submissions">
      <div className="row">
        <h2 style={{ margin: 0 }}>User-supplied information</h2>
        <button type="button" className="small" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="add-info">
          + Add information
        </button>
      </div>
      <p className="muted">Submitted information is not trusted by default: the system opens the link, traces the original source, checks content and timing, checks for duplicates and screens for possible non-public material. Available time = submission time.</p>
      {open && (
        <form className="panel" onSubmit={submit} data-testid="submission-form">
          <fieldset>
            <legend>Type</legend>
            <label>
              <input type="radio" name="kind" checked={kind === "link"} onChange={() => setKind("link")} /> Link
            </label>
            <label>
              <input type="radio" name="kind" checked={kind === "text"} onChange={() => setKind("text")} /> Text
            </label>
            <label className="muted">
              <input type="radio" name="kind" disabled /> File (not available yet)
            </label>
          </fieldset>
          {kind === "link" ? (
            <label>
              Link
              <input type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" maxLength={2048} style={{ width: "100%" }} />
            </label>
          ) : (
            <label>
              Text
              <textarea required value={text} onChange={(e) => setText(e.target.value)} maxLength={20000} rows={4} style={{ width: "100%" }} />
            </label>
          )}
          <fieldset>
            <legend>Categories (choose any, or leave empty for the system to assign)</legend>
            {CATEGORIES.filter((c) => c !== "market_data").map((c) => (
              <label key={c}>
                <input type="checkbox" checked={cats.includes(c)} onChange={(e) => setCats(e.target.checked ? [...cats, c] : cats.filter((x) => x !== c))} /> {CATEGORY_LABEL[c]}
              </label>
            ))}
          </fieldset>
          <label>
            Why it matters (optional)
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} style={{ width: "100%" }} />
          </label>
          <div>
            <button type="submit" disabled={busy} data-testid="submit-info">
              Submit
            </button>
          </div>
        </form>
      )}
      {msg && <p role="status">{msg}</p>}
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
      {subs.length > 0 && (
        <>
          <ul className="items" data-testid="submission-list">
            {subs.map((s) => {
              const done = isTerminal(s.status);
              const c = continuable(s, force);
              const added = s.final_categories.filter((x) => !s.user_categories.includes(x));
              return (
                <li key={s.submission_id} data-testid={`sub-${s.submission_id}`} className={s.status === "rejected_restricted" ? "restricted" : ""}>
                  <div>
                    <label>
                      <input
                        type="checkbox"
                        aria-label={`Select ${s.submission_id}`}
                        disabled={!done || s.status === "rejected_restricted"}
                        checked={picked.includes(s.submission_id)}
                        onChange={(e) => setPicked(e.target.checked ? [...picked, s.submission_id] : picked.filter((x) => x !== s.submission_id))}
                      />{" "}
                    </label>
                    <span className={`badge ${GOOD.has(s.status) ? "ok" : BAD.has(s.status) ? "bad" : done ? "warn" : ""}`} data-testid="sub-status">
                      {!done && <span className="spinner" aria-hidden />} {lbl(SUBMISSION_STATUS_LABEL, s.status)}
                    </span>{" "}
                    <span style={{ overflowWrap: "anywhere" }}>{s.url ?? s.text}</span>
                  </div>
                  <div className="muted" data-testid="sub-categories">
                    Categories: {s.final_categories.filter((x) => s.user_categories.includes(x)).map((x) => lbl(CATEGORY_LABEL, x)).join(", ") || "left to the system"}
                    {added.length > 0 &&
                      ` · Added by system: ${added
                        .map((x) => {
                          const conf = s.system_categories.find((y) => y.category === x)?.confidence;
                          return `${lbl(CATEGORY_LABEL, x)}${conf !== undefined ? ` (${conf.toFixed(2)})` : ""}`;
                        })
                        .join(", ")}`}
                  </div>
                  {done && (s.verification.checks ?? []).length > 0 && (
                    <details>
                      <summary>Verification details</summary>
                      <ul data-testid="sub-checks">
                        {(s.verification.checks ?? []).map((k) => (
                          <li key={k.check}>
                            {k.result === "pass" ? "✓" : k.result === "fail" ? "✗" : "–"} {lbl(CHECK_LABEL, k.check)}
                            {k.note ? ` · ${k.note}` : ""}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                  {s.missed_by_system && <div className="badge warn">Missed by the system: the original source predates this run; logged for the data source post-mortem review</div>}
                  {s.status === "duplicate" && s.verification.duplicate_of_item_id && (
                    <div>
                      Already in the system: <Link href={`/stock/${ticker}/collection?item=${s.verification.duplicate_of_item_id}#item-${s.verification.duplicate_of_item_id}`}>View original item</Link>
                    </div>
                  )}
                  {done && !c.ok && <div className="muted">{c.why}</div>}
                  {s.supplement_run_id && (
                    <div>
                      <Link href={`/stock/${ticker}/supplement/${s.supplement_run_id}`}>Supplement run result →</Link>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="row">
            <label>
              <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} /> Re-analyze anyway (duplicate items)
            </label>
            <button type="button" disabled={!canGo || busy} onClick={continueAnalysis} data-testid="continue-analysis">
              Continue analysis →
            </button>
          </div>
          <p className="muted">Continue analysis = an incremental supplement run: it reuses the items already collected in this run, only refreshes market data, searches incrementally and adds the selected user items. Results are scored separately and at first are visible only to you and researchers.</p>
        </>
      )}
    </section>
  );
}
