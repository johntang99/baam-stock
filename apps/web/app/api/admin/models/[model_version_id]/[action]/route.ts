import { body, str } from "@/lib/admin";
import type { ModelAction } from "@/lib/data/admin-types";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

const ACTIONS = new Set(["shadow", "submit", "approve", "reject"]);

// POST /api/admin/models/{id}/{shadow|submit|approve|reject} {evaluation_id?, note?, audience?}. The role, gate,
// shadow minimum and four-eyes rules are checked by the database functions (migration 0013).
export async function POST(req: Request, { params }: { params: Promise<{ model_version_id: string; action: string }> }) {
  const { model_version_id, action } = await params;
  return handle(async (db, viewer) => {
    if (!ACTIONS.has(action)) throw new DataError("not_found", action);
    const b = await body(req);
    const audience = str(b.audience) as "internal" | undefined;
    const slices = Array.isArray(b.slices) ? b.slices.filter((x): x is string => typeof x === "string") : undefined;
    return json(await db.modelAction(viewer, action as ModelAction, model_version_id, { evaluation_id: str(b.evaluation_id), note: str(b.note), audience, slices }));
  });
}
