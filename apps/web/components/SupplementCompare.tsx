"use client";

import type { EventAnalysisVersions, Predictions } from "contracts";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { TRACE_KIND_LABEL } from "@/lib/collection";
import type { SupplementView } from "@/lib/data/types";
import { label, TARGET_LABEL } from "@/lib/format";
import { SUBMISSION_STATUS_LABEL } from "@/lib/submissions";

const ACTIVE = new Set(["queued", "running"]);
const EXPL: Record<string, string> = { supported: "有依据", partial: "部分解释", insufficient: "证据不足" };
const CLASSES = ["outperform", "flat", "underperform"] as const;
const CLASS_CN: Record<string, string> = { outperform: "跑赢", flat: "持平", underperform: "跑输" };

interface Step {
  step: number;
  kind: string;
  conclusion: string;
  inputs?: { item_ids?: string[] };
}
const steps = (a: EventAnalysisVersions | null): Step[] => ((a?.reasoning_trace ?? []) as unknown as Step[]) ?? [];
const status = (a: EventAnalysisVersions | null) => ((a?.market_explanation as { status?: string } | undefined)?.status ?? null);
const pctx = (v: number | undefined) => (v === undefined ? "—" : `${Math.round(v * 100)}%`);

function Analysis({ a, other, ticker, side }: { a: EventAnalysisVersions | null; other: EventAnalysisVersions | null; ticker: string; side: "before" | "after" }) {
  if (!a) return <p className="muted">{side === "before" ? "补充前没有事件分析（只有行情事实）。" : "没有事件分析可补充：只更新了快照与预测。"}</p>;
  const known = new Set(steps(other).map((s) => s.conclusion));
  return (
    <>
      <p>
        v{a.analysis_version} · 解释状态 {label(EXPL, status(a))} · {steps(a).length} 步
      </p>
      <ol className="trace">
        {steps(a).map((s) => {
          const fresh = side === "after" && !known.has(s.conclusion);
          return (
            <li key={s.step} className={fresh ? "focus" : undefined} data-testid={fresh ? "new-step" : undefined}>
              <span className="badge">{label(TRACE_KIND_LABEL, s.kind)}</span> {s.conclusion}
              {fresh &&
                (s.inputs?.item_ids ?? []).map((i) => (
                  <Link key={i} href={`/stock/${ticker}/collection?item=${i}#item-${i}`} className="muted">
                    {" "}
                    [条目]
                  </Link>
                ))}
            </li>
          );
        })}
      </ol>
    </>
  );
}

function PredTable({ before, after }: { before: Predictions[]; after: Predictions[] }) {
  const rows = before.map((b) => ({ b, a: after.find((x) => x.target_row_id === b.target_row_id) ?? null }));
  for (const a of after) if (!before.some((b) => b.target_row_id === a.target_row_id)) rows.push({ b: null as unknown as Predictions, a });
  return (
    <div className="table-wrap">
      <table data-testid="pred-compare">
        <thead>
          <tr>
            <th>目标</th>
            <th>补充前</th>
            <th>补充后（含用户补充，单独计分）</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ b, a }) => {
            const fmt = (p: Predictions | null) => {
              if (!p) return "—";
              const pr = p.probabilities as Record<string, number> | null | undefined;
              if (pr && typeof pr.outperform === "number") return CLASSES.map((c) => `${CLASS_CN[c]} ${pctx(pr[c])}`).join(" · ");
              return p.abstain_reason ?? (p.predicted_class ? label(CLASS_CN, p.predicted_class) : "幅度区间");
            };
            const t = (b ?? a)!.target_row_id;
            return (
              <tr key={t} data-testid={`cmp-${t}`}>
                <td>{label(TARGET_LABEL, t)}</td>
                <td>{fmt(b)}</td>
                <td>
                  {fmt(a)}
                  {a && <span className="muted"> · {a.sampling_rule}{a.is_primary ? "" : "，不进主评分"}</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// 补充前后对比 (DP 2.29; MP §7.2 rule 1): the original analysis / predictions next to the supplement's. Polls until the
// supplement run finishes.
export function SupplementCompare({ ticker, initial }: { ticker: string; initial: SupplementView }) {
  const [v, setV] = useState(initial);
  const id = initial.run.pipeline_run_id;
  const active = ACTIVE.has(v.run.status);
  const load = useCallback(async () => {
    const r = await fetch(`/api/pipeline-runs/${id}/supplement`, { cache: "no-store" });
    if (r.ok) setV(await r.json());
  }, [id]);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 600);
    return () => clearInterval(t);
  }, [active, load]);
  const shared = v.submissions.length > 0 && v.submissions.every((s) => s.visibility === "shared");
  return (
    <section data-testid="supplement-compare">
      <p>
        <span className="badge warn">含用户补充</span>{" "}
        <span className="muted" data-testid="visibility-note">
          {shared ? "所用用户条目均已核验，结果已共享给所有人。" : "结果只对提交者与研究员可见；用户条目核验通过后才共享。"}
        </span>
      </p>
      <ul>
        {v.submissions.map((s) => (
          <li key={s.submission_id}>
            {label(SUBMISSION_STATUS_LABEL, s.status)} · <span style={{ overflowWrap: "anywhere" }}>{s.url ?? s.text}</span>
          </li>
        ))}
      </ul>
      {active ? (
        <p role="status" data-testid="compare-waiting">
          <span className="spinner" aria-hidden /> 补充运行进行中，完成后显示对比…
        </p>
      ) : v.run.status === "failed" || v.run.status === "cancelled" ? (
        <p className="error">补充运行未完成（{v.run.status}）；原分析与预测不受影响。</p>
      ) : (
        <>
          <h2>分析</h2>
          <div className="compare" data-testid="analysis-compare">
            <div>
              <h3>补充前</h3>
              <Analysis a={v.before.analysis} other={null} ticker={ticker} side="before" />
            </div>
            <div>
              <h3>补充后</h3>
              <Analysis a={v.after.analysis} other={v.before.analysis} ticker={ticker} side="after" />
            </div>
          </div>
          <h2>预测</h2>
          <PredTable before={v.before.predictions} after={v.after.predictions} />
          <p className="muted">原分析版本、原预测与时刻表槽位预测都不变；下一槽位仍按计划完整运行。</p>
        </>
      )}
    </section>
  );
}
