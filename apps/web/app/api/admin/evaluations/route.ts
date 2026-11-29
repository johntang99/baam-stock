import { requireRole } from "@/lib/admin";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/evaluations?candidate= (researcher+)
export async function GET(req: Request) {
  const candidate = new URL(req.url).searchParams.get("candidate") ?? undefined;
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    return json(await db.evaluations(candidate));
  });
}
