import { body, requireRole, str } from "@/lib/admin";
import type { Audience } from "@/lib/data/backoffice-types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/access/invitations {email, app_role, audience, note?} (admin; DP 3.10): an invitation-only account.
// Sending the sign-in e-mail is a separate, outward-facing step that is off until configured (OQ-74).
export async function POST(req: Request) {
  return handle(async (db, viewer) => {
    requireRole(viewer, "admin");
    const b = await body(req);
    return json(await db.invite(viewer, str(b.email) ?? "", str(b.app_role) ?? "viewer", (str(b.audience) ?? "selected_v1") as Audience, str(b.note)));
  });
}
