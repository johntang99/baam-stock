import { requireRole } from "@/lib/admin";
import type { FvaTarget } from "@/lib/data/backoffice-types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/fva?target=regular_60m|regular_60m_move (researcher+; DP 3.15): latest report, drift checks, queue
export async function GET(req: Request) {
  const target = (new URL(req.url).searchParams.get("target") === "regular_60m_move" ? "regular_60m_move" : "regular_60m") as FvaTarget;
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    return json(await db.fvaBackOffice(target));
  });
}
