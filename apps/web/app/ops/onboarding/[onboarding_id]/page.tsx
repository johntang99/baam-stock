import Link from "next/link";
import { notFound } from "next/navigation";

import { OnboardingActions, ProfileReview } from "@/components/OnboardingForms";
import { attempt, Failed } from "@/components/States";
import { ONBOARDING_STAGES, ROLE_RANK } from "@/lib/data/types";
import { etDateTime, STAGE_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";


export const dynamic = "force-dynamic";

interface Item {
  item: string;
  label?: string;
  stage?: string;
  status: string;
  evidence?: string | null;
  detail?: Record<string, unknown>;
}

const STATUS: Record<string, string> = { todo: "待办", done: "完成", failed: "未通过", waived: "已豁免" };
const GATES: [string, string, number][] = [
  ["years", "分钟行情年数", 3],
  ["coverage_pct", "覆盖率 %", 95],
  ["qualifying_quote_pct", "合格报价率 %", 95],
  ["sync_success_pct", "同步成功率 %", 95],
  ["news_time_known_pct", "新闻时间精度已知 %", 90],
];

type Detail = Record<string, unknown>;
const d = (items: Item[], name: string): Detail => (items.find((i) => i.item === name)?.detail ?? {}) as Detail;
const n3 = (x: unknown) => (typeof x === "number" ? x.toFixed(4) : "—");

/** Stages 6-8 (DP 3.08-3.09; AC-33): training pool, models, per-company score, shadow progress, company offset, approval. */
function ModelStages({ items, policy }: { items: Item[]; policy: string }) {
  const ds = d(items, "dataset");
  const ev = d(items, "model_eval");
  const sh = d(items, "shadow_days");
  const ap = d(items, "approval");
  if (ds.not_applicable) return <p className="muted" data-testid="model-stages">{String(ds.not_applicable)}</p>;
  if (!ds.dataset_version_id && !ev.models) return <p className="muted" data-testid="model-stages">数据校验通过后，第 ⑥ 步把新公司加入训练池。</p>;
  const models = (ev.models ?? {}) as Record<string, string>;
  const score = (ap.company_score ?? ev.company_score ?? null) as Detail | null;
  const offset = { ...((ev.company_offset ?? {}) as Detail), ...((ap.company_offset ?? {}) as Detail) };
  const sessions = Number(sh.sessions ?? 0);
  const needed = Number(sh.needed ?? 20);
  return (
    <div data-testid="model-stages">
      <dl className="kv">
        <dt>训练数据集</dt>
        <dd data-testid="onb-dataset">
          {ds.dataset_version_id ? <Link href={`/admin/datasets/${String(ds.dataset_version_id)}`}>{String(ds.dataset_version_id)}</Link> : "—"}
          {Array.isArray(ds.pool) ? ` · 训练池 ${(ds.pool as string[]).join(", ")}` : ""}
          {ds.n_rows_new_security !== undefined ? ` · 新公司 ${String(ds.n_rows_new_security)} 行` : ""}
        </dd>
        <dt>参数策略</dt>
        <dd data-testid="onb-policy">{policy === "market_sector_only" ? "市场 + 行业参数（market_sector_only）" : "启用公司偏移（company_offset_candidate）"}</dd>
        <dt>模型</dt>
        <dd data-testid="onb-models">
          {models.market_sector && (
            <>
              市场 + 行业层 <Link href={`/admin/models?a=${String(ev.comparator ?? "")}&b=${models.market_sector}`}>{models.market_sector}</Link>
            </>
          )}
          {models.market_sector_company && (
            <>
              {" · "}公司偏移候选 <Link href={`/admin/models?a=${models.market_sector}&b=${models.market_sector_company}`}>{models.market_sector_company}</Link>
            </>
          )}
          {ev.comparator ? ` · 对照（线上）${String(ev.comparator)}` : ""}
        </dd>
        <dt>留出期评估</dt>
        <dd data-testid="onb-holdout">
          {ev.holdout_evaluation_id ? <Link href={`/admin/evaluations/${String(ev.holdout_evaluation_id)}`}>{String(ev.holdout_evaluation_id)}</Link> : "—"}
          {ev.gate_result ? ` · ${ev.gate_result === "pass" ? "达标" : "未达标"}` : ""}
        </dd>
        <dt>本公司成绩</dt>
        <dd data-testid="onb-company-score">
          {score
            ? `n = ${String(score.n)} · Brier 候选 ${n3(score.brier_candidate)} / 线上 ${n3(score.brier_comparator)} · 配对差 ${n3(score.brier_paired_diff)}`
            : "—"}
        </dd>
        <dt>影子（本公司）</dt>
        <dd data-testid="onb-shadow">
          {sessions} / {needed} 个交易日{sessions < needed ? " · 未满，不能提交审批" : " · 已满"}
        </dd>
        <dt>公司偏移</dt>
        <dd data-testid="onb-offset">
          {offset.enabled === true
            ? "已启用：留出与影子都改善（D-36）"
            : offset.enabled === false
              ? `未启用：${Array.isArray(offset.failed_conditions) && offset.failed_conditions.length ? (offset.failed_conditions as string[]).join(", ") : "未通过 D-36"}`
              : "候选：留出与影子都改善后才启用（D-36）"}
        </dd>
        <dt>审批</dt>
        <dd data-testid="onb-approval">
          {ap.deployment_id
            ? `已上线 · ${String(ap.submitted_model_version_id)} · 审批人 ${String(ap.approved_by ?? "—")} · ${String(ap.deployment_id)}`
            : ap.submitted_model_version_id
              ? (
                  <>
                    已提交 {String(ap.submitted_model_version_id)}（{String(ap.submitted_by ?? "")}）· 等待 reviewer · <Link href="/admin/approvals">审批页</Link>
                  </>
                )
              : "影子满 20 个交易日且门槛通过后自动提交；由另一位 reviewer 审批"}
        </dd>
      </dl>
    </div>
  );
}

// One onboarding request: stage track, checklist, backfill report vs D-35, profile review, actions, audit.
export default async function OnboardingDetail({
  params,
  searchParams,
}: {
  params: Promise<{ onboarding_id: string }>;
  searchParams: SearchParams;
}) {
  const { onboarding_id } = await params;
  const { db, viewer } = await pageContext(searchParams);
  const r = await attempt(() => db.onboarding(onboarding_id));
  if (!r.ok) return <Failed error={r.error} retry={`/ops/onboarding/${onboarding_id}`} />;
  if (!r.data) notFound();
  const { request: o, audit } = r.data;
  const items = o.checklist as unknown as Item[];
  const rep = (o.backfill_report ?? null) as Record<string, number | boolean | null> | null;
  const profileItem = items.find((i) => i.item === "profile");
  const draft = profileItem?.detail?.draft as Record<string, unknown> | undefined;
  const cur = (ONBOARDING_STAGES as readonly string[]).indexOf(o.stage);
  return (
    <main>
      <p>
        <Link href="/ops/onboarding">← 接入列表</Link>
      </p>
      <h1>
        {o.ticker} <small className="muted">{o.onboarding_id}</small>
      </h1>
      <p className="row">
        <span className="badge" data-testid="onboarding-stage">
          {STAGE_LABEL[o.stage] ?? o.stage}
        </span>
        <span className="muted">
          CIK {o.cik ?? "—"} · {o.primary_exchange ?? "—"} · 目标 {o.target_tier} · {o.param_policy}
        </span>
      </p>
      {o.blocked_reason && (
        <p className="state failed" role="alert" data-testid="blocked-reason">
          受阻：{o.blocked_reason}
        </p>
      )}
      <ol className="row" style={{ listStyle: "none", padding: 0 }} aria-label="阶段">
        {ONBOARDING_STAGES.map((s, i) => (
          <li key={s} className={`badge ${i < cur ? "ok" : i === cur ? "warn" : ""}`}>
            {STAGE_LABEL[s]}
          </li>
        ))}
      </ol>
      {o.stage === "profile_review" && profileItem?.status !== "done" && draft && <ProfileReview id={o.onboarding_id} draft={draft} />}
      <OnboardingActions
        id={o.onboarding_id}
        stage={o.stage}
        failedItems={items.filter((i) => i.status === "failed").map((i) => ({ item: i.item, label: i.label ?? i.item }))}
        isAdmin={ROLE_RANK[viewer.role] >= ROLE_RANK.admin}
      />
      <h2>检查清单</h2>
      <div className="table-wrap">
        <table data-testid="checklist">
          <thead>
            <tr>
              <th>项目</th>
              <th>阶段</th>
              <th>状态</th>
              <th>依据</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={4} className="muted">
                  清单将在第一步运行后生成。
                </td>
              </tr>
            ) : (
              items.map((i) => (
                <tr key={i.item} data-testid={`item-${i.item}`} data-status={i.status}>
                  <td>{i.label ?? i.item}</td>
                  <td>{STAGE_LABEL[i.stage ?? ""] ?? i.stage}</td>
                  <td>
                    <span className={`badge ${i.status === "done" ? "ok" : i.status === "failed" ? "bad" : i.status === "waived" ? "warn" : ""}`}>
                      {STATUS[i.status] ?? i.status}
                    </span>
                  </td>
                  <td className="muted">{i.evidence ?? ""}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      <h2>训练、影子与审批（⑥–⑧）</h2>
      <ModelStages items={items} policy={String(o.param_policy)} />
      <h2>回填报告</h2>
      {rep ? (
        <div className="table-wrap">
          <table data-testid="backfill-report">
            <thead>
              <tr>
                <th>指标</th>
                <th>数值</th>
                <th>门槛（D-35）</th>
              </tr>
            </thead>
            <tbody>
              {GATES.map(([k, label, min]) => {
                const v = rep[k] as number | null | undefined;
                const below = v === null || v === undefined || v < min;
                return (
                  <tr key={k}>
                    <td>{label}</td>
                    <td className={below ? "error" : ""}>{v ?? "—"}</td>
                    <td>≥ {min}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {rep.synthetic ? <p className="muted">合成数据（虚构）：真实回填等待行情供应商（D-13）。</p> : null}
        </div>
      ) : (
        <p className="muted">尚未回填。</p>
      )}
      <h2>审计记录</h2>
      <ul data-testid="audit">
        {audit.map((a) => (
          <li key={a.audit_id}>
            {etDateTime(a.at)} · {a.action} · {a.actor}
            {a.item ? ` · ${a.item}` : ""}
            {a.from_stage || a.to_stage ? ` · ${a.from_stage ?? "—"} → ${a.to_stage ?? "—"}` : ""}
            {a.reason ? ` · 原因：${a.reason}` : ""}
          </li>
        ))}
      </ul>
    </main>
  );
}
