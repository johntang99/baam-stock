import { body, requireRole, str } from "@/lib/admin";
import type { Audience } from "@/lib/data/backoffice-types";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/access/users/{user_id} {action: change|revoke, app_role?, audience?, reason} (admin; DP 3.10). A
// revoke takes effect at once (the database's latest grant wins over the sign-in token).
export async function POST(req: Request, { params }: { params: Promise<{ user_id: string }> }) {
  const { user_id } = await params;
  return handle(async (db, viewer) => {
    requireRole(viewer, "admin");
    const b = await body(req);
    const reason = str(b.reason) ?? "";
    if (b.action === "revoke") return json(await db.revokeAccess(viewer, user_id, reason));
    if (b.action !== "change") throw new DataError("invalid", "action must be change or revoke");
    return json(await db.changeAccess(viewer, user_id, str(b.app_role) ?? "viewer", (str(b.audience) ?? "selected_v1") as Audience, reason));
  });
}
