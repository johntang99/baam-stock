import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/ops/alerts/{id}/ack — who and when are recorded; a second ack keeps the first (AC-36)
export async function POST(_req: Request, { params }: { params: Promise<{ alert_id: string }> }) {
  const { alert_id } = await params;
  return handle(async (db, viewer) => json(await db.ackAlert(viewer, alert_id)));
}
