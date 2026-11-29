"use client";

import type { UserSubmissions } from "contracts";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { CATEGORIES, CATEGORY_LABEL } from "@/lib/collection";
import { CHECK_LABEL, continuable, isTerminal, SUBMISSION_STATUS_LABEL } from "@/lib/submissions";

const GOOD = new Set(["verified_primary", "media_level"]);
const BAD = new Set(["rejected_restricted", "fetch_failed"]);
const lbl = (m: Record<string, string>, k: string) => m[k] ?? k;

// ① 信息采集 · 用户补充信息 (DP 2.29; D-47, D-48): add a link or text with categories, watch the verification, then
// "继续分析 →" starts an incremental supplement run. Polls while a submission is still being verified.
export function SubmissionPanel({ securityId, ticker, initial }: { securityId: string; ticker: string; initial: UserSubmissions[] }) {
  const router = useRouter();
  const [subs, setSubs] = useState<UserSubmissions[]>(initial);
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<"link" | "text">("link");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [cats, setCats] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [force, setForce] = useState(false);

  const reload = useCallback(async () => {
    const r = await fetch(`/api/securities/${securityId}/submissions`, { cache: "no-store" });
    if (r.ok) setSubs(await r.json());
  }, [securityId]);

  const pending = subs.some((s) => !isTerminal(s.status));
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(reload, 700);
    return () => clearInterval(t);
  }, [pending, reload]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const body = kind === "link" ? { input_kind: "link", url: url.trim(), user_categories: cats, user_note: note || null } : { input_kind: "text", text, user_categories: cats, user_note: note || null };
      const r = await fetch(`/api/securities/${securityId}/submissions`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error?.message ?? `HTTP ${r.status}`);
      setMsg(j.created ? "已提交，系统正在核验。" : "这条信息你已提交过，显示原提交。");
      setUrl("");
      setText("");
      setNote("");
      setCats([]);
      await reload();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
    } finally {
      setBusy(false);
    }
  }

  async function continueAnalysis() {
    setBusy(true);
    setErr(null);
    try {
      const r = await fetch("/api/pipeline-runs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ mode: "supplement", security_id: securityId, submission_ids: picked, force }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error?.message ?? `HTTP ${r.status}`);
      router.push(`/stock/${ticker}/supplement/${j.pipeline_run_id}`);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
      setBusy(false);
    }
  }

  const ok = (s: UserSubmissions) => continuable(s, force).ok;
  const chosen = subs.filter((s) => picked.includes(s.submission_id));
  const canGo = chosen.length > 0 && chosen.every(ok);

  return (
    <section className="card" data-testid="submissions">
      <div className="row">
        <h2 style={{ margin: 0 }}>用户补充信息</h2>
        <button type="button" className="small" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="add-info">
          ＋ 添加信息
        </button>
      </div>
      <p className="muted">提交的信息不默认可信：系统会打开链接、追溯原始来源、核对内容与时间、查重并筛查疑似未公开材料。可用时间 = 提交时间。</p>
      {open && (
        <form className="panel" onSubmit={submit} data-testid="submission-form">
          <fieldset>
            <legend>类型</legend>
            <label>
              <input type="radio" name="kind" checked={kind === "link"} onChange={() => setKind("link")} /> 链接
            </label>
            <label>
              <input type="radio" name="kind" checked={kind === "text"} onChange={() => setKind("text")} /> 文本
            </label>
            <label className="muted">
              <input type="radio" name="kind" disabled /> 文件（暂未开放）
            </label>
          </fieldset>
          {kind === "link" ? (
            <label>
              链接
              <input type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" maxLength={2048} style={{ width: "100%" }} />
            </label>
          ) : (
            <label>
              文本
              <textarea required value={text} onChange={(e) => setText(e.target.value)} maxLength={20000} rows={4} style={{ width: "100%" }} />
            </label>
          )}
          <fieldset>
            <legend>类别（可多选，也可留空交给系统分配）</legend>
            {CATEGORIES.filter((c) => c !== "market_data").map((c) => (
              <label key={c}>
                <input type="checkbox" checked={cats.includes(c)} onChange={(e) => setCats(e.target.checked ? [...cats, c] : cats.filter((x) => x !== c))} /> {CATEGORY_LABEL[c]}
              </label>
            ))}
          </fieldset>
          <label>
            为什么重要（可选）
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} style={{ width: "100%" }} />
          </label>
          <div>
            <button type="submit" disabled={busy} data-testid="submit-info">
              提交
            </button>
          </div>
        </form>
      )}
      {msg && <p role="status">{msg}</p>}
      {err && (
        <p className="error" role="alert">
          {err}
        </p>
      )}
      {subs.length > 0 && (
        <>
          <ul className="items" data-testid="submission-list">
            {subs.map((s) => {
              const done = isTerminal(s.status);
              const c = continuable(s, force);
              const added = s.final_categories.filter((x) => !s.user_categories.includes(x));
              return (
                <li key={s.submission_id} data-testid={`sub-${s.submission_id}`} className={s.status === "rejected_restricted" ? "restricted" : ""}>
                  <div>
                    <label>
                      <input
                        type="checkbox"
                        aria-label={`选择 ${s.submission_id}`}
                        disabled={!done || s.status === "rejected_restricted"}
                        checked={picked.includes(s.submission_id)}
                        onChange={(e) => setPicked(e.target.checked ? [...picked, s.submission_id] : picked.filter((x) => x !== s.submission_id))}
                      />{" "}
                    </label>
                    <span className={`badge ${GOOD.has(s.status) ? "ok" : BAD.has(s.status) ? "bad" : done ? "warn" : ""}`} data-testid="sub-status">
                      {!done && <span className="spinner" aria-hidden />} {lbl(SUBMISSION_STATUS_LABEL, s.status)}
                    </span>{" "}
                    <span style={{ overflowWrap: "anywhere" }}>{s.url ?? s.text}</span>
                  </div>
                  <div className="muted" data-testid="sub-categories">
                    类别：{s.final_categories.filter((x) => s.user_categories.includes(x)).map((x) => lbl(CATEGORY_LABEL, x)).join("、") || "交给系统"}
                    {added.length > 0 &&
                      ` · 系统追加：${added
                        .map((x) => {
                          const conf = s.system_categories.find((y) => y.category === x)?.confidence;
                          return `${lbl(CATEGORY_LABEL, x)}${conf !== undefined ? `（${conf.toFixed(2)}）` : ""}`;
                        })
                        .join("、")}`}
                  </div>
                  {done && (s.verification.checks ?? []).length > 0 && (
                    <details>
                      <summary>核验明细</summary>
                      <ul data-testid="sub-checks">
                        {(s.verification.checks ?? []).map((k) => (
                          <li key={k.check}>
                            {k.result === "pass" ? "✓" : k.result === "fail" ? "✗" : "–"} {lbl(CHECK_LABEL, k.check)}
                            {k.note ? ` · ${k.note}` : ""}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                  {s.missed_by_system && <div className="badge warn">系统漏采：原始来源早于本次运行，已记入数据源复盘</div>}
                  {s.status === "duplicate" && s.verification.duplicate_of_item_id && (
                    <div>
                      已在系统中：<Link href={`/stock/${ticker}/collection?item=${s.verification.duplicate_of_item_id}#item-${s.verification.duplicate_of_item_id}`}>查看原条目</Link>
                    </div>
                  )}
                  {done && !c.ok && <div className="muted">{c.why}</div>}
                  {s.supplement_run_id && (
                    <div>
                      <Link href={`/stock/${ticker}/supplement/${s.supplement_run_id}`}>补充运行结果 →</Link>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="row">
            <label>
              <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} /> 仍要重新分析（重复条目）
            </label>
            <button type="button" disabled={!canGo || busy} onClick={continueAnalysis} data-testid="continue-analysis">
              继续分析 →
            </button>
          </div>
          <p className="muted">继续分析 = 增量补充运行：复用本次已采集的条目，只刷新行情、增量检索并加入所选用户条目；结果单独计分，先只对你与研究员可见。</p>
        </>
      )}
    </section>
  );
}
