import { handle, json } from "@/lib/api";
import { checkSubmission } from "@/lib/submissions";

export const dynamic = "force-dynamic";

// GET /api/securities/{id}/submissions — own submissions (viewer) / all (researcher+), newest first (RLS)
export async function GET(_req: Request, { params }: { params: Promise<{ security_id: string }> }) {
  const { security_id } = await params;
  return handle(async (db) => json(await db.submissions(security_id)));
}

// POST /api/securities/{id}/submissions (DC §6; D-47): {input_kind, url?|text?, user_categories[], user_note?}
// -> 202 {submission_id, created, status}; verification runs asynchronously; the same URL / text again -> 200, original
export async function POST(req: Request, { params }: { params: Promise<{ security_id: string }> }) {
  const { security_id } = await params;
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return json({ error: { code: "invalid", message: "body must be JSON" } }, 400);
  }
  return handle(async (db, viewer) => {
    const c = checkSubmission(body);
    if (!c.ok) return json({ error: { code: "invalid", message: c.error } }, 400);
    const r = await db.submit(viewer, security_id, c.input);
    return json(r, r.created ? 202 : 200);
  });
}
