import { handle, json } from "@/lib/api";
import { checkOnboardingCreate } from "@/lib/data/validate";

export const dynamic = "force-dynamic";

// GET /api/ops/onboarding — onboarding requests (researcher+; RLS)
export async function GET() {
  return handle(async (db) => json(await db.onboardings()));
}

// POST /api/ops/onboarding {ticker, target_tier} — starts stage 1; the same open ticker returns the existing request
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return json({ error: { code: "invalid", message: "body must be JSON" } }, 400);
  }
  return handle(async (db, viewer) => {
    const c = checkOnboardingCreate(body);
    if (!c.ok) return json({ error: { code: "invalid", message: c.error } }, 400);
    const r = await db.createOnboarding(viewer, c.ticker, c.tier);
    return json(r, r.created ? 201 : 200);
  });
}
