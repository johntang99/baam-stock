import { handle, json } from "@/lib/api";
import { DataError } from "@/lib/data/types";

export const dynamic = "force-dynamic";

// GET /api/submissions/{id} (DC §6) — submission and verification detail (own or researcher+, RLS)
export async function GET(_req: Request, { params }: { params: Promise<{ submission_id: string }> }) {
  const { submission_id } = await params;
  return handle(async (db) => {
    const s = await db.submission(submission_id);
    if (!s) throw new DataError("not_found", submission_id);
    return json(s);
  });
}
