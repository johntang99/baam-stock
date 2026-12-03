// Display state and snapshot validity (DP 2.22; DC §3.7 display_state; D-41; AC-49). Mirrors the SQL functions
// prediction_display_state_at() / security_snapshot_current_at() of migration 0005, so the fixture source and the
// Supabase views give the same answer; display_state is derived, never stored.
import type { Predictions, SecurityStateSnapshots } from "contracts";

export type DisplayState = "current" | "superseded" | "expired" | "settled";
export interface Validity {
  display_state: DisplayState;
  superseded_by: string | null;
}

const ms = (t: string | null | undefined): number => (t ? Date.parse(t) : Number.NaN);

/** Display state of every published prediction at time `at` (ms since epoch). */
export function displayStates(preds: Predictions[], at: number): Map<string, Validity> {
  const published = preds.filter((p) => p.published_at && ms(p.published_at) <= at);
  const out = new Map<string, Validity>();
  for (const p of published) {
    const next = published
      .filter((x) => x.supersedes_prediction_id === p.prediction_id)
      .sort((a, b) => ms(b.published_at) - ms(a.published_at))[0];
    let state: DisplayState = "current";
    if (p.status === "settled" || p.status === "unsettleable") state = "settled";
    else if (next) state = "superseded";
    else if (at > ms(p.valid_until)) state = "expired";
    out.set(p.prediction_id, { display_state: state, superseded_by: next?.prediction_id ?? null });
  }
  return out;
}

/** The snapshot's explanation is past its valid_until (D-41: "Expired"). */
export function snapshotExpired(sn: Pick<SecurityStateSnapshots, "valid_until"> | null, at: number): boolean {
  return !!sn && at > ms(sn.valid_until);
}

export const DISPLAY_STATE_LABEL: Record<DisplayState, string> = {
  current: "Current",
  superseded: "Superseded by a newer version",
  expired: "Expired, awaiting settlement",
  settled: "Settled",
};
