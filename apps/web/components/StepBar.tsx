import Link from "next/link";

import { BUCKETS } from "@/lib/collection";
import { label } from "@/lib/format";
import type { StepData } from "@/lib/steps";

const EXPL: Record<string, string> = { supported: "Supported", partial: "Partly explained", insufficient: "Insufficient evidence" };

// Top of the stock page (DP 2.26; MP §2.1): Overview · ① Collection → ② Analysis & reasoning → ③ Predictions. Each step links to its own view.
export function StepBar({ ticker, active, d }: { ticker: string; active: "overview" | "collection" | "reasoning"; d: StepData }) {
  const c = d.collection?.run.counts as Record<string, number> | undefined;
  const base = `/stock/${ticker}`;
  return (
    <nav className="steps" aria-label="Three steps of this run" data-testid="step-bar">
      <Link href={base} className={`stepx overview${active === "overview" ? " active" : ""}`} aria-current={active === "overview" ? "page" : undefined}>
        Overview
      </Link>
      <Link href={`${base}/collection`} className={`stepx${active === "collection" ? " active" : ""}`} aria-current={active === "collection" ? "page" : undefined} data-testid="step-1">
        <strong>① Collection</strong>
        {!d.canSeeCollection ? (
          <span className="muted">Researcher and above only</span>
        ) : c ? (
          <span>
            <span data-testid="step1-fetched">Fetched {c.fetched ?? 0}</span>
            {BUCKETS.map((b) => (
              <span key={b.key} data-testid={`step1-${b.key}`}>
                {" "}· {b.label} {c[b.key] ?? 0}
              </span>
            ))}
          </span>
        ) : (
          <span className="muted">No collection record yet</span>
        )}
      </Link>
      <span className="arrow" aria-hidden>
        →
      </span>
      <Link href={`${base}/reasoning`} className={`stepx${active === "reasoning" ? " active" : ""}`} aria-current={active === "reasoning" ? "page" : undefined} data-testid="step-2">
        <strong>② Analysis & reasoning</strong>
        <span>
          {d.traceSteps > 0 ? `${d.traceSteps} steps` : "No event analysis"}
          {d.reasoning ? ` · ${label(EXPL, d.reasoning.snapshot.explanation_status)}` : ""}
        </span>
      </Link>
      <span className="arrow" aria-hidden>
        →
      </span>
      <Link href={`${base}#predictions`} className="stepx" data-testid="step-3">
        <strong>③ Predictions</strong>
        <span>{d.current === null ? "—" : `${d.current} current`}</span>
      </Link>
    </nav>
  );
}
