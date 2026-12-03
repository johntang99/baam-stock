import Link from "next/link";
import { notFound } from "next/navigation";

import { attempt, Failed } from "@/components/States";
import { ValuationRow } from "@/components/ValuationRow";
import { etDateTime, label, MILESTONE_LABEL, MILESTONE_STATUS_LABEL } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

interface Stmt {
  text: string;
}

// Event detail (DC §6 GET /api/events/{id}?version=n): per security, the latest (or requested) analysis version.
export default async function EventPage({ params, searchParams }: { params: Promise<{ event_id: string }>; searchParams: SearchParams }) {
  const { event_id } = await params;
  const sp = await searchParams;
  const v = first(sp.version);
  const { db } = await pageContext(Promise.resolve(sp));
  const r = await attempt(() => db.event(event_id, v ? Number(v) : undefined));
  if (!r.ok) return <Failed error={r.error} retry={`/events/${event_id}`} />;
  if (!r.data) notFound();
  const { event: e, links, milestones, selected, versions } = r.data;
  const when = (m: (typeof milestones)[number]) => m.actual_at ?? m.expected_at ?? "";
  const ordered = [...milestones].sort((a, b) => when(a).localeCompare(when(b)));
  return (
    <main>
      <h1>{e.identity_key}</h1>
      <p className="row">
        <span className="badge">{e.category}</span>
        <span className="badge">Progress {e.progress_status}</span>
        <span className="badge">Evidence {e.evidence_status}</span>
        <small className="muted">First seen {etDateTime(e.first_seen_at)}</small>
      </p>
      <h2>Related securities</h2>
      <ul>
        {links.map((l) => (
          <li key={l.security_id}>
            {l.security_id} · {l.relation}
            {l.exposure_note ? ` · ${l.exposure_note}` : ""}
          </li>
        ))}
      </ul>
      <h2>Milestones</h2>
      {ordered.length === 0 ? (
        <p className="muted">No milestones yet.</p>
      ) : (
        <ul data-testid="milestones">
          {ordered.map((m) => (
            <li key={m.milestone_id} data-milestone={m.milestone_type} data-status={m.status}>
              <strong>{label(MILESTONE_LABEL, m.milestone_type)}</strong> · {label(MILESTONE_STATUS_LABEL, m.status)}{" "}
              {etDateTime(m.actual_at ?? m.expected_at ?? null)}
              {m.decision_body ? ` · ${m.decision_body}` : ""}
            </li>
          ))}
        </ul>
      )}
      {ordered.some((m) => m.milestone_type === "regulatory_clearance" && m.status === "occurred") &&
        !ordered.some((m) => m.milestone_type === "closing" && m.status === "occurred") && (
          <p className="muted" data-testid="clearance-note">
            Regulatory clearance is not the same as closing; closing must be confirmed separately by an official source such as the company's 8-K.
          </p>
        )}
      <h2>Analysis versions</h2>
      <p>
        {[...new Set(versions.map((a) => a.analysis_version))].map((n) => (
          <Link key={n} href={`/events/${event_id}?version=${n}`} style={{ marginRight: "0.6rem" }}>
            v{n}
          </Link>
        ))}
      </p>
      {selected.map((a) => {
        const ex = (a.market_explanation ?? {}) as { status?: string; observed_facts?: Stmt[]; unexplained?: Stmt[] };
        return (
          <article className="card" key={a.analysis_id} style={{ marginBottom: "0.6rem" }}>
            <h3>
              {a.security_id} · v{a.analysis_version} · {a.analysis_kind}
              <small className="muted">{etDateTime(a.published_at ?? null)}</small>
            </h3>
            <p>Explanation status: {ex.status ?? "—"}</p>
            <ValuationRow explanation={a.market_explanation} />
            <ul>
              {(ex.observed_facts ?? []).map((s, i) => (
                <li key={`f${i}`}>{s.text}</li>
              ))}
              {(ex.unexplained ?? []).map((s, i) => (
                <li key={`u${i}`} className="muted">
                  {s.text}
                </li>
              ))}
            </ul>
          </article>
        );
      })}
    </main>
  );
}
