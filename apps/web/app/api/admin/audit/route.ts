import { requireRole } from "@/lib/admin";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/admin/audit (researcher+; DP 3.13): the audit trail (newest first) and the compliance runs
export async function GET() {
  return handle(async (db, viewer) => {
    requireRole(viewer, "researcher");
    return json({ audit: await db.auditTrail(200), compliance: await db.complianceRuns(20) });
  });
}
