import { CLASS_LABEL, label } from "@/lib/format";

const ORDER = ["outperform", "flat", "underperform"];

// One bar per class; the called class is drawn in the accent colour and in bold, so the call never relies on colour alone.
export function ProbBars({ probs, predicted }: { probs: Record<string, number>; predicted: string | null }) {
  const keys = [...ORDER.filter((k) => k in probs), ...Object.keys(probs).filter((k) => !ORDER.includes(k))];
  const top = predicted ?? keys.reduce((a, b) => (probs[b] > probs[a] ? b : a), keys[0]);
  return (
    <div data-testid="prob-bars" role="list" aria-label="Probabilities">
      {keys.map((k) => {
        const v = Math.max(0, Math.min(1, probs[k]));
        return (
          <div key={k} className={`probbar${k === top ? " top" : ""}`} role="listitem" data-testid={`prob-${k}`}>
            <span>
              {label(CLASS_LABEL, k)}
              {k === top ? " ✓" : ""}
            </span>
            <div className="track" aria-hidden="true">
              <div className="fill" style={{ width: `${(v * 100).toFixed(1)}%` }} />
            </div>
            <span className="pct">{(v * 100).toFixed(0)}%</span>
          </div>
        );
      })}
    </div>
  );
}
