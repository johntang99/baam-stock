import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

const STATUSES = new Set(["queued", "running", "succeeded", "failed", "retry_wait", "dead"]);

// GET /api/ops/jobs?status= — queue counts and recent jobs
export async function GET(req: Request) {
  const status = new URL(req.url).searchParams.get("status") ?? undefined;
  if (status && !STATUSES.has(status)) return json({ error: { code: "invalid", message: "unknown status" } }, 400);
  return handle(async (db) => json(await db.jobs(status, 100)));
}
