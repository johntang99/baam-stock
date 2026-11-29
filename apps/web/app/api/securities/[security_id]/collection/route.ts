import { handle, json } from "@/lib/api";
import type { CollectionQuery } from "@/lib/collection";
import { DataError } from "@/lib/data/types";
import { canSeeCollection } from "@/lib/steps";

export const dynamic = "force-dynamic";

// GET /api/securities/{id}/collection?run=&channel=&category=&disposition=&q=&cursor=&focus= (DC §6; DP 2.26)
// -> {run, items, total, offset, next_cursor, prev_cursor, focus_found}; researcher+ (collection rows, 0007)
export async function GET(req: Request, { params }: { params: Promise<{ security_id: string }> }) {
  const { security_id } = await params;
  const sp = new URL(req.url).searchParams;
  const q: CollectionQuery = {};
  for (const k of ["channel", "category", "disposition", "q", "cursor", "focus"] as const) {
    const v = sp.get(k)?.trim();
    if (v) q[k] = v.slice(0, 100);
  }
  return handle(async (db, viewer) => {
    if (!canSeeCollection(viewer)) throw new DataError("forbidden", "collection items are visible to researchers and above");
    const v = await db.collection(security_id, q, sp.get("run") ?? undefined);
    if (!v) throw new DataError("not_found", `no collection run for ${security_id}`);
    return json(v);
  });
}
