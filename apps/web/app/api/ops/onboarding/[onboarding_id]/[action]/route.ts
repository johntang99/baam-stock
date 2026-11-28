import { handle, json } from "@/lib/api";
import { checkOnboardingAction } from "@/lib/data/validate";

export const dynamic = "force-dynamic";

// POST /api/ops/onboarding/{id}/{advance|block|unblock|reject|waive-item|approve-profile} (DC §6; roles in the DB)
export async function POST(req: Request, { params }: { params: Promise<{ onboarding_id: string; action: string }> }) {
  const { onboarding_id, action } = await params;
  let body: unknown = {};
  try {
    const t = await req.text();
    body = t ? JSON.parse(t) : {};
  } catch {
    return json({ error: { code: "invalid", message: "body must be JSON" } }, 400);
  }
  return handle(async (db, viewer) => {
    const c = checkOnboardingAction(action, body);
    if (!c.ok) return json({ error: { code: "invalid", message: c.error } }, 400);
    return json(await db.onboardingAction(viewer, onboarding_id, c.action), action === "advance" ? 202 : 200);
  });
}
