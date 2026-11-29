import { body, str } from "@/lib/admin";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/deployments/{id}/rollback {reason} (reviewer+): the replaced model is live again; nothing already
// published changes (AC-22)
export async function POST(req: Request, { params }: { params: Promise<{ deployment_id: string }> }) {
  const { deployment_id } = await params;
  return handle(async (db, viewer) => {
    const b = await body(req);
    const r = await db.modelAction(viewer, "rollback", deployment_id, { note: str(b.reason) ?? str(b.note) });
    return json({ deployment_id: r.result });
  });
}
