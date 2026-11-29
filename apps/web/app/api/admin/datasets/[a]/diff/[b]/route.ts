import { requireRole } from "@/lib/admin";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/datasets/{a}/diff/{b}: added / removed / corrected / filtered counts and samples (DP 3.01).
// diff = null when the comparison has not been computed yet (`sr dataset-diff a b`).
export async function GET(_req: Request, { params }: { params: Promise<{ a: string; b: string }> }) {
  const { a, b } = await params;
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    const r = await db.datasetCompare(b, a);
    if (!r || !r.base) throw new DataError("not_found", `${a} / ${b}`);
    return json(r);
  });
}
