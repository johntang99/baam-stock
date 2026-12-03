import { etTime, label, QUALITY_LABEL } from "@/lib/format";

// Quality marker (DP 2.07, 2.22): stale / partial / failed show the last valid time (ET).
export function QualityBadge({ quality, lastValidAt }: { quality: string; lastValidAt?: string | null }) {
  const cls = quality === "ok" ? "ok" : quality === "failed" ? "bad" : "warn";
  return (
    <span className={`badge ${cls}`} data-testid={`quality-${quality}`}>
      Data quality: {label(QUALITY_LABEL, quality)}
      {quality !== "ok" && lastValidAt ? ` · last valid ${etTime(lastValidAt)}` : ""}
    </span>
  );
}
