import { requireRole } from "@/lib/admin";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/models/{id}/compare/{other}: both model versions with their parameter summaries (DP 3.07)
export async function GET(_req: Request, { params }: { params: Promise<{ model_version_id: string; other: string }> }) {
  const { model_version_id, other } = await params;
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    const ms = await db.modelVersions();
    const a = ms.find((m) => m.model_version_id === model_version_id);
    const b = ms.find((m) => m.model_version_id === other);
    if (!a || !b) throw new DataError("not_found", `${model_version_id} / ${other}`);
    return json({ a, b });
  });
}
