import Link from "next/link";

import { BUCKETS } from "@/lib/collection";
import { label } from "@/lib/format";
import type { StepData } from "@/lib/steps";

const EXPL: Record<string, string> = { supported: "有依据", partial: "部分解释", insufficient: "证据不足" };

// Top of the stock page (DP 2.26; MP §2.1): 概览 · ① 信息采集 → ② 分析与推理 → ③ 预测. Each step links to its own view.
export function StepBar({ ticker, active, d }: { ticker: string; active: "overview" | "collection" | "reasoning"; d: StepData }) {
  const c = d.collection?.run.counts as Record<string, number> | undefined;
  const base = `/stock/${ticker}`;
  return (
    <nav className="steps" aria-label="本次运行三步" data-testid="step-bar">
      <Link href={base} className={`stepx overview${active === "overview" ? " active" : ""}`} aria-current={active === "overview" ? "page" : undefined}>
        概览
      </Link>
      <Link href={`${base}/collection`} className={`stepx${active === "collection" ? " active" : ""}`} aria-current={active === "collection" ? "page" : undefined} data-testid="step-1">
        <strong>① 信息采集</strong>
        {!d.canSeeCollection ? (
          <span className="muted">研究员及以上可见</span>
        ) : c ? (
          <span>
            <span data-testid="step1-fetched">检索 {c.fetched ?? 0}</span>
            {BUCKETS.map((b) => (
              <span key={b.key} data-testid={`step1-${b.key}`}>
                {" "}· {b.label} {c[b.key] ?? 0}
              </span>
            ))}
          </span>
        ) : (
          <span className="muted">暂无采集记录</span>
        )}
      </Link>
      <span className="arrow" aria-hidden>
        →
      </span>
      <Link href={`${base}/reasoning`} className={`stepx${active === "reasoning" ? " active" : ""}`} aria-current={active === "reasoning" ? "page" : undefined} data-testid="step-2">
        <strong>② 分析与推理</strong>
        <span>
          {d.traceSteps > 0 ? `${d.traceSteps} 步` : "无事件分析"}
          {d.reasoning ? ` · ${label(EXPL, d.reasoning.snapshot.explanation_status)}` : ""}
        </span>
      </Link>
      <span className="arrow" aria-hidden>
        →
      </span>
      <Link href={`${base}#predictions`} className="stepx" data-testid="step-3">
        <strong>③ 预测</strong>
        <span>{d.current === null ? "—" : `当前 ${d.current} 条`}</span>
      </Link>
    </nav>
  );
}
