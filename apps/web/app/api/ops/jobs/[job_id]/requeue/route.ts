import { handle, json } from "@/lib/api";

export const dynamic = "force-dynamic";

// POST /api/ops/jobs/{id}/requeue — admin puts a dead job back in the queue (runbook worker-crash)
export async function POST(_req: Request, { params }: { params: Promise<{ job_id: string }> }) {
  const { job_id } = await params;
  return handle(async (db, viewer) => json(await db.requeueJob(viewer, job_id)));
}
