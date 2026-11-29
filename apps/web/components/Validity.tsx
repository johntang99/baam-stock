import Link from "next/link";

import { etTime } from "@/lib/format";
import { DISPLAY_STATE_LABEL, type Validity } from "@/lib/validity";

// DP 2.22 (AC-49 P2): snapshot expiry and prediction display state (superseded / expired / settled).
export function ExpiredBadge({ validUntil }: { validUntil: string }) {
  return (
    <span className="badge warn" data-testid="snapshot-expired" title={`有效至 ${etTime(validUntil)}`}>
      已过期 · 有效至 {etTime(validUntil)}
    </span>
  );
}

export function rowClass(v: Validity | undefined | null): string | undefined {
  return v?.display_state === "superseded" ? "superseded" : undefined;
}

export function DisplayState({ v }: { v: Validity | undefined | null }) {
  if (!v) return <span className="muted">—</span>;
  const cls = v.display_state === "current" ? "ok" : v.display_state === "expired" ? "warn" : "";
  return (
    <span data-testid={`display-${v.display_state}`}>
      <span className={`badge ${cls}`}>{DISPLAY_STATE_LABEL[v.display_state]}</span>
      {v.superseded_by && (
        <>
          {" "}
          <Link href={`/predictions/${v.superseded_by}`} data-testid="superseded-link">
            查看新版 →
          </Link>
        </>
      )}
    </span>
  );
}
