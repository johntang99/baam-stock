import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/ops/alerts?open=true
export async function GET(req: Request) {
  const open = new URL(req.url).searchParams.get("open") === "true";
  return handle(async (db) => json(await db.alerts(open)));
}
