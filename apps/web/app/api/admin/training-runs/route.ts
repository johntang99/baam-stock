import { body, requireRole, str } from "@/lib/admin";
import { RECIPES } from "@/lib/data/admin-types";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/training-runs (researcher+)
export async function GET() {
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    return json(await db.trainingRuns(100));
  });
}

// POST /api/admin/training-runs {dataset_version_id, recipe} -> 202 queued (the worker trains; DP 3.07)
export async function POST(req: Request) {
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    const b = await body(req);
    const ds = str(b.dataset_version_id);
    const recipe = str(b.recipe) ?? "market_logit";
    if (!ds) throw new DataError("invalid", "dataset_version_id is required");
    if (!(RECIPES as readonly string[]).includes(recipe)) throw new DataError("invalid", `recipe must be one of ${RECIPES.join(", ")}`);
    return json(await db.requestTraining(viewer, ds, recipe), 202);
  });
}
