import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/ops/onboarding/{id} — request, checklist, backfill report and audit trail
export async function GET(_req: Request, { params }: { params: Promise<{ onboarding_id: string }> }) {
  const { onboarding_id } = await params;
  return handle(async (db) => {
    const d = await db.onboarding(onboarding_id);
    return d ? json(d) : json({ error: { code: "not_found", message: onboarding_id } }, 404);
  });
}
