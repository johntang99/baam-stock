import { body, requireRole, str } from "@/lib/admin";
import type { Audience } from "@/lib/data/backoffice-types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/deployments/{id}/audience {audience, slices?, note} (reviewer+; DP 3.10, D-33): open or narrow the
// visibility level of the live model. Opening needs a passing audience assessment and only its passing slices
// (checked by deployment_set_audience); nothing opens automatically.
export async function POST(req: Request, { params }: { params: Promise<{ deployment_id: string }> }) {
  const { deployment_id } = await params;
  return handle(async (db, viewer) => {
    requireRole(viewer, "reviewer");
    const b = await body(req);
    const slices = Array.isArray(b.slices) ? b.slices.filter((x): x is string => typeof x === "string") : [];
    return json(await db.setAudience(viewer, deployment_id, (str(b.audience) ?? "internal") as Audience, slices, str(b.note) ?? ""));
  });
}
