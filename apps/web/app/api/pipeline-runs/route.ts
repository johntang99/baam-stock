import { handle, json } from "@/lib/api";
import { checkRunRequest } from "@/lib/data/validate";

export const dynamic = "force-dynamic";

// POST /api/pipeline-runs — one-click run (DC §6): 202 {pipeline_run_id}; the same request again returns that run.
// {mode: "supplement", security_id, submission_ids, force?} is "Continue analysis" (继续分析, D-48): the base run is the security's
// latest finished live run (chosen by the database); one per user per security per 2 minutes.
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return json({ error: { code: "invalid", message: "body must be JSON" } }, 400);
  }
  const b = (typeof body === "object" && body !== null ? body : {}) as Record<string, unknown>;
  if (b.mode === "supplement") {
    const ids = b.submission_ids;
    if (typeof b.security_id !== "string" || !/^sec_[a-z0-9]{1,16}$/.test(b.security_id))
      return json({ error: { code: "invalid", message: "security_id like sec_nvda" } }, 400);
    if (!Array.isArray(ids) || ids.length === 0 || ids.length > 20 || !ids.every((x) => typeof x === "string" && /^sub_[A-Za-z0-9]{1,40}$/.test(x)))
      return json({ error: { code: "invalid", message: "submission_ids: 1-20 ids like sub_…" } }, 400);
    return handle(async (db, viewer) => {
      const r = await db.requestSupplement(viewer, b.security_id as string, [...new Set(ids as string[])], b.force === true);
      return json(r, r.created ? 202 : 200);
    });
  }
  return handle(async (db, viewer) => {
    const c = checkRunRequest(body, viewer);
    if (!c.ok) return json({ error: { code: c.status === 403 ? "forbidden" : "invalid", message: c.error } }, c.status);
    const r = await db.requestRun(viewer, c.req);
    return json(r, r.created ? 202 : 200);
  });
}

// GET /api/pipeline-runs?limit= — run history (own runs for viewers, all for researchers: RLS)
export async function GET(req: Request) {
  const limit = Math.min(Number(new URL(req.url).searchParams.get("limit") ?? 20) || 20, 100);
  return handle(async (db) => json(await db.runs(limit)));
}
