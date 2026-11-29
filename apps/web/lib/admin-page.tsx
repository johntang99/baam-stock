// Page guard for the training back office: researcher and above (DC §10; MP §2.2).
import { Failed } from "@/components/States";
import { DataError, ROLE_RANK } from "@/lib/data/types";
import type { Viewer } from "@/lib/data/types";

export function denied(viewer: Viewer, retry: string) {
  return ROLE_RANK[viewer.role] < ROLE_RANK.researcher ? <Failed error={new DataError("forbidden", "researcher+")} retry={retry} /> : null;
}

export const pct = (v: unknown) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "—");
export const num = (v: unknown, d = 3) => (typeof v === "number" ? v.toFixed(d) : "—");
export const ci = (v: unknown, d = 3) =>
  Array.isArray(v) && typeof v[0] === "number" && typeof v[1] === "number" ? `[${v[0].toFixed(d)}, ${v[1].toFixed(d)}]` : "—";
