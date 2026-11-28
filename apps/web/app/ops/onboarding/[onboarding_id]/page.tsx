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
