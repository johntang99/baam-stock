"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/** Accept / reject one docket milestone candidate (DP 2.20, AC-47). The role is checked by the data layer. */
export function CandidateReview({ id, eventId }: { id: string; eventId: string | null }) {
  const router = useRouter();
  const [ev, setEv] = useState(eventId ?? "");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function decide(decision: "accepted" | "rejected") {
    setErr(null);
    const r = await fetch(`/api/ops/milestone-candidates/${id}/review`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ decision, event_id: ev, note }),
    });
    if (!r.ok) return setErr(String(((await r.json()).error?.message as string) ?? "Failed"));
    router.refresh();
  }
  return (
    <span className="row" data-testid={`review-${id}`}>
      <input value={ev} onChange={(e) => setEv(e.target.value)} placeholder="event_id" aria-label="Event" size={22} />
      <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (required to reject)" aria-label="Note" />
      <button type="button" className="small" onClick={() => decide("accepted")}>
        Confirm
      </button>
      <button type="button" className="small danger" onClick={() => decide("rejected")}>
        Reject
      </button>
      {err && (
        <small className="error" role="alert">
          {err}
        </small>
      )}
    </span>
  );
}
