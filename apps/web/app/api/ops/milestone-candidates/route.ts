import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/ops/milestone-candidates?status=pending_review — docket milestone candidates (DP 2.20, AC-47)
export async function GET(req: Request) {
  const status = new URL(req.url).searchParams.get("status") ?? undefined;
  return handle(async (db) => json(await db.milestoneCandidates(status)));
}
