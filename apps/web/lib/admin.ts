// Shared helpers for the training back office routes and pages (DP 3.07).
import { DataError, ROLE_RANK } from "./data/types.ts";
import type { Role, Viewer } from "./data/types.ts";

export function requireRole(viewer: Viewer, role: Role): void {
  if (ROLE_RANK[viewer.role] < ROLE_RANK[role]) throw new DataError("forbidden", `${role} or above`);
}

export async function body(req: Request): Promise<Record<string, unknown>> {
  try {
    const b = await req.json();
    return b && typeof b === "object" ? (b as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
