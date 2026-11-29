import { body, str } from "@/lib/admin";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/deployments {to_model_version_id, note, audience?} — approval by a reviewer (DC §6). The model's own
// scope is deployed; the database refuses anything not submitted with a passing evaluation.
export async function POST(req: Request) {
  return handle(async (db, viewer) => {
    const b = await body(req);
    const id = str(b.to_model_version_id);
    if (!id) throw new DataError("invalid", "to_model_version_id is required");
    const r = await db.modelAction(viewer, "approve", id, { note: str(b.note), audience: str(b.audience) as "internal" | undefined });
    return json({ deployment_id: r.result }, 201);
  });
}
