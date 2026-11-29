import { handle, json } from "@/lib/api";
import { DataError } from "@/lib/data/types";

export const dynamic = "force-dynamic";

// POST /api/ops/milestone-candidates/{id}/review {decision: accepted|rejected, event_id?, note?} — reviewer and
// above; an accepted candidate becomes an occurred event milestone citing the docket document (AC-47)
export async function POST(req: Request, { params }: { params: Promise<{ candidate_id: string }> }) {
  const { candidate_id } = await params;
  return handle(async (db, viewer) => {
    const b = (await req.json().catch(() => ({}))) as { decision?: string; event_id?: string; note?: string };
    if (b.decision !== "accepted" && b.decision !== "rejected") throw new DataError("invalid", "decision must be accepted or rejected");
    return json(await db.reviewCandidate(viewer, candidate_id, b.decision, b.event_id || undefined, b.note || undefined));
  });
}
