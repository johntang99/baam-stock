import Link from "next/link";
import { notFound } from "next/navigation";

import { attempt, Empty, Failed } from "@/components/States";
import { StepBar } from "@/components/StepBar";
import { ValuationRow } from "@/components/ValuationRow";
import { CHANNEL_LABEL, TRACE_KIND_LABEL } from "@/lib/collection";
import type { ReasoningView } from "@/lib/data/types";
import { etDateTime, etSeconds, label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";
import { stepData } from "@/lib/steps";

export const dynamic = "force-dynamic";

interface Inputs {
  quote_ids?: string[];
  evidence_ids?: string[];
  item_ids?: string[];
  analysis_ids?: string[];
}
interface TraceStep {
  step: number;
  kind: string;
  inputs?: Inputs;
  rule?: string | null;
  conclusion: string;
  confidence?: string | null;
}
type Statement = string | ({ text: string; trace_step?: number | null } & Inputs);

const CONF: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SECTIONS: [string, string][] = [
  ["observed_facts", "已观察事实"],
  ["possible_drivers", "可能驱动"],
  ["counter_evidence", "反向证据"],
  ["unexplained", "未解释部分"],
  ["concurrent_events", "同时发生（不作为原因）"],
];

/** Citation links: items and evidence jump to the step-1 entry (highlighted), quotes to the quote table below. */
function Refs({ ticker, inputs, refs }: { ticker: string; inputs: Inputs; refs: ReasoningView["refs"] }) {
  const toItem = (id: string) => `/stock/${ticker}/collection?item=${encodeURIComponent(id)}#item-${id}`;
  const out: React.ReactNode[] = [];
  for (const id of inputs.item_ids ?? []) {
    const it = refs.items[id];
    out.push(
      <Link key={`i${id}`} href={toItem(id)} data-testid={`ref-item-${id}`}>
        [{it ? `${label(CHANNEL_LABEL, it.channel)}：${it.title}` : id}]
      </Link>,
    );
  }
  for (const id of inputs.evidence_ids ?? []) {
    const e = refs.evidence[id];
    const target = e?.item_ids[0];
    const text = `[证据：${e?.claim ?? id}${e ? ` · ${e.verification_status}` : ""}]`;
    out.push(
      target ? (
        <Link key={`e${id}`} href={toItem(target)} data-testid={`ref-evidence-${id}`}>
          {text}
        </Link>
      ) : (
        <span key={`e${id}`} className="muted" data-testid={`ref-evidence-${id}`}>
          {text}
        </span>
      ),
    );
  }
  for (const id of inputs.quote_ids ?? []) {
    const q = refs.quotes[id];
    out.push(
      <Link key={`q${id}`} href={`/stock/${ticker}/reasoning?quote=${encodeURIComponent(id)}#quote-${id}`} data-testid={`ref-quote-${id}`}>
        [报价 {q ? `${etSeconds(q.quote_ts)} ${q.mid ?? q.last ?? "—"}` : id}]
      </Link>,
    );
  }
  return out.length ? <div className="refs">{out}</div> : null;
}

// ② 分析与推理 (DP 2.26; D-46; AC-58): the reasoning chain step by step (inputs, rule, conclusion) and the explanation
// statements, every citation linking to the collection item or quote it rests on.
export default async function Reasoning({ params, searchParams }: { params: Promise<{ ticker: string }>; searchParams: SearchParams }) {
  const { ticker } = await params;
  const sp = await searchParams;
  const { db, viewer } = await pageContext(searchParams);
  const sr = await attempt(() => db.security(ticker));
  if (!sr.ok) return <Failed error={sr.error} retry={`/stock/${ticker}/reasoning`} />;
  const s = sr.data;
  if (!s) notFound();
  const d = await stepData(db, viewer, s);
  const focusQuote = first(sp.quote);
  const rr = s.snapshot ? await attempt(() => db.reasoning(s.snapshot!.snapshot_id)) : null;
  const v = rr?.ok ? rr.data : null;
  return (
    <main>
      <h1>
        {s.ticker} <small className="muted">② 分析与推理</small>
      </h1>
      <StepBar ticker={s.ticker} active="reasoning" d={d} />
      {rr && !rr.ok ? (
        <Failed error={rr.error} retry={`/stock/${ticker}/reasoning`} />
      ) : !v ? (
        <Empty>暂无快照，无法展示推理。</Empty>
      ) : (
        <>
          <section className="card">
            <dl className="kv">
              <dt>快照</dt>
              <dd>
                <code>{v.snapshot.snapshot_id}</code> · {etDateTime(v.snapshot.analysis_as_of)}
              </dd>
              <dt>解释</dt>
              <dd>{v.snapshot.explanation_summary}</dd>
            </dl>
          </section>
          {v.analyses.length === 0 ? (
            <Empty>本次快照没有事件分析：只有行情事实，未发现新催化剂。</Empty>
          ) : (
            v.analyses.map((a) => {
              const trace = (a.reasoning_trace ?? []) as unknown as TraceStep[];
              const expl = (a.market_explanation ?? {}) as unknown as Record<string, Statement[] | string>;
              return (
                <section key={a.analysis_id} data-testid={`analysis-${a.analysis_id}`}>
                  <h2>
                    {a.event_identity ?? a.event_id} <small className="muted">v{a.analysis_version} · {a.analysis_kind}</small>
                  </h2>
                  <ValuationRow explanation={a.market_explanation} />
                  <h3>推理链</h3>
                  {trace.length === 0 ? (
                    <Empty>这个分析版本没有推理链记录。</Empty>
                  ) : (
                    <ol className="trace" data-testid="trace">
                      {trace.map((t) => (
                        <li key={t.step} id={`step-${a.analysis_id}-${t.step}`} data-testid={`trace-step-${t.step}`}>
                          <div>
                            <strong>{t.step}.</strong> <span className="badge">{label(TRACE_KIND_LABEL, t.kind)}</span> {t.conclusion}
                            {t.confidence ? <span className="muted"> · 置信度 {label(CONF, t.confidence)}</span> : null}
                          </div>
                          {t.rule && <div className="muted">规则：{t.rule}</div>}
                          <Refs ticker={s.ticker} inputs={t.inputs ?? {}} refs={v.refs} />
                        </li>
                      ))}
                    </ol>
                  )}
                  <h3>解释陈述</h3>
                  {SECTIONS.map(([k, title]) => {
                    const list = Array.isArray(expl[k]) ? (expl[k] as Statement[]) : [];
                    if (list.length === 0) return null;
                    return (
                      <div key={k} data-testid={`expl-${k}`}>
                        <h4>{title}</h4>
                        <ul className="trace">
                          {list.map((st, i) =>
                            typeof st === "string" ? (
                              <li key={i}>{st}</li>
                            ) : (
                              <li key={i}>
                                {st.text}
                                {st.trace_step ? (
                                  <a href={`#step-${a.analysis_id}-${st.trace_step}`} className="muted">
                                    {" "}
                                    （第 {st.trace_step} 步）
                                  </a>
                                ) : null}
                                <Refs ticker={s.ticker} inputs={st} refs={v.refs} />
                              </li>
                            ),
                          )}
                        </ul>
                      </div>
                    );
                  })}
                </section>
              );
            })
          )}
          {Object.keys(v.refs.quotes).length > 0 && (
            <>
              <h2>引用的报价</h2>
              <div className="table-wrap">
                <table className="quotes" data-testid="quotes">
                  <thead>
                    <tr>
                      <th>报价</th>
                      <th>时间</th>
                      <th>买/卖</th>
                      <th>中间价</th>
                      <th>合格</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.values(v.refs.quotes).map((q) => (
                      <tr key={q.quote_id} id={`quote-${q.quote_id}`} data-testid={`quote-${q.quote_id}`} className={q.quote_id === focusQuote ? "focus" : undefined}>
                        <td>
                          <code>{q.quote_id}</code>
                        </td>
                        <td>{etSeconds(q.quote_ts)}</td>
                        <td>
                          {q.bid ?? "—"} / {q.ask ?? "—"}
                        </td>
                        <td>{q.mid ?? "—"}</td>
                        <td>{q.is_qualifying ? "是" : "否"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </main>
  );
}
