import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// GET /api/ops/sources — latest health row per source (researcher+; RLS)
export async function GET() {
  return handle(async (db) => json(await db.sourceHealth()));
}
