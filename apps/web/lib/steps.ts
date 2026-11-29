// The three-step bar of the stock page (DP 2.26; MP §2.1; AC-58): ① counts come straight from collection_runs.counts,
// ② from the snapshot's reasoning traces, ③ the predictions currently shown (display_state current).
import { ROLE_RANK } from "./data/types.ts";
import type { CollectionView, DataSource, ReasoningView, SecuritySummary, Viewer } from "./data/types.ts";

export interface StepData {
  canSeeCollection: boolean; // collection rows are researcher+ (migration 0007)
  collection: CollectionView | null;
  reasoning: ReasoningView | null;
  traceSteps: number;
  current: number | null;
}

export const canSeeCollection = (v: Viewer): boolean => ROLE_RANK[v.role] >= ROLE_RANK.researcher;

export async function stepData(db: DataSource, viewer: Viewer, s: SecuritySummary, currentPredictions?: number): Promise<StepData> {
  const see = canSeeCollection(viewer);
  const [collection, reasoning, current] = await Promise.all([
    see ? db.collection(s.security_id, {}).catch(() => null) : Promise.resolve(null),
    s.snapshot ? db.reasoning(s.snapshot.snapshot_id).catch(() => null) : Promise.resolve(null),
    currentPredictions !== undefined
      ? Promise.resolve(currentPredictions)
      : db
          .predictions({ security_id: s.security_id, limit: 50 })
          .then(async (ps) => Object.values(await db.validity(ps.map((p) => p.prediction_id))).filter((v) => v.display_state === "current").length)
          .catch(() => null),
  ]);
  const traceSteps = reasoning?.analyses.reduce((n, a) => n + ((a.reasoning_trace as unknown[] | undefined)?.length ?? 0), 0) ?? 0;
  return { canSeeCollection: see, collection, reasoning, traceSteps, current };
}
