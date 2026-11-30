import { body, str } from "@/lib/admin";
import type { ErrorCause, FollowUp } from "@/lib/data/backoffice-types";
import { CAUSE_LABEL, FOLLOW_UP_LABEL } from "@/lib/data/backoffice-types";
import { DataError } from "@/lib/data/types";
import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/admin/reviews/{item_id}/tag {cause, follow_up?, note?} (researcher+; DP 3.11, MEMO E-6): one more cause
// tag on a review item (append-only, audited by error_review_tag).
export async function POST(req: Request, { params }: { params: Promise<{ item_id: string }> }) {
  const { item_id } = await params;
  return handle(async (db, viewer) => {
    const b = await body(req);
    const cause = str(b.cause);
    const follow = str(b.follow_up) ?? "none";
    if (!cause || !(cause in CAUSE_LABEL)) throw new DataError("invalid", "unknown cause");
    if (!(follow in FOLLOW_UP_LABEL)) throw new DataError("invalid", "unknown follow-up");
    return json(await db.tagReview(viewer, item_id, cause as ErrorCause, follow as FollowUp, str(b.note)));
  });
}
