import { etDateTime } from "@/lib/format";

interface Valuation {
  as_of?: string;
  fwd_pe?: number | null;
  fwd_pe_pctile_3y?: number | null;
  peer_median_fwd_pe?: number | null;
  ev_sales_ntm?: number | null;
  source_id?: string;
  note?: string;
}

// Valuation background (DP 1.24 UI part; AC-42; DC market_explanation.valuation_context): shown only when the analysis
// has one (a licensed source exists), always with its as_of; background only, never a model input. No row otherwise.
export function ValuationRow({ explanation }: { explanation: unknown }) {
  const v = (explanation as { valuation_context?: Valuation | null } | null)?.valuation_context;
  if (!v) return null;
  const parts = [
    v.fwd_pe != null ? `Forward P/E ${v.fwd_pe.toFixed(1)}` : null,
    v.fwd_pe_pctile_3y != null ? `${Math.round(v.fwd_pe_pctile_3y * 100)}th pctile (3y)` : null,
    v.peer_median_fwd_pe != null ? `Peer median ${v.peer_median_fwd_pe.toFixed(1)}` : null,
    v.ev_sales_ntm != null ? `EV/Sales ${v.ev_sales_ntm.toFixed(1)}` : null,
  ].filter(Boolean);
  return (
    <p className="muted" data-testid="valuation-row">
      Valuation context (background only, not a model input): {parts.join(" · ")}
      {v.note ? ` · ${v.note}` : ""} · as of {etDateTime(v.as_of ?? null)}
      {v.source_id ? ` · source ${v.source_id}` : ""}
    </p>
  );
}
