import { handle, json } from "@/lib/api";
import { DataError } from "@/lib/data/types";

export const dynamic = "force-dynamic";

// GET /api/snapshots/{id}/reasoning (DC §6; DP 2.26) -> {snapshot, analyses (reasoning_trace, market_explanation), refs}
export async function GET(_req: Request, { params }: { params: Promise<{ snapshot_id: string }> }) {
  const { snapshot_id } = await params;
  return handle(async (db) => {
    const v = await db.reasoning(snapshot_id);
    if (!v) throw new DataError("not_found", snapshot_id);
    return json(v);
  });
}
