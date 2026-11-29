import { requireRole } from "@/lib/admin";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/training-runs/{id}: run, its metrics and the models it registered (researcher+)
export async function GET(_req: Request, { params }: { params: Promise<{ training_run_id: string }> }) {
  const { training_run_id } = await params;
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    const r = await db.trainingRun(training_run_id);
    if (!r) throw new DataError("not_found", training_run_id);
    return json(r);
  });
}
