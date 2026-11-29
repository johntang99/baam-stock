import { handle, json } from "@/lib/api";
import { DataError } from "@/lib/data/types";

export const dynamic = "force-dynamic";

// GET /api/pipeline-runs/{id}/supplement (DP 2.29) — a supplement run with its analysis / predictions before and after
export async function GET(_req: Request, { params }: { params: Promise<{ pipeline_run_id: string }> }) {
  const { pipeline_run_id } = await params;
  return handle(async (db) => {
    const v = await db.supplement(pipeline_run_id);
    if (!v) throw new DataError("not_found", pipeline_run_id);
    return json(v);
  });
}
