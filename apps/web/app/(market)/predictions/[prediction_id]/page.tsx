import Link from "next/link";
import { notFound } from "next/navigation";

import { attempt, Failed } from "@/components/States";
import { DisplayState } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, pp, STATUS_LABEL, TARGET_LABEL, TRACK_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Prediction detail (DC §6 GET /api/predictions/{id}): locked inputs and every settlement version.
export default async function PredictionPage({
  params,
  searchParams,
}: {
  params: Promise<{ prediction_id: string }>;
  searchParams: SearchParams;
}) {
  const { prediction_id } = await params;
  const { db } = await pageContext(searchParams);
  const r = await attempt(() => db.prediction(prediction_id));
  if (!r.ok) return <Failed error={r.error} retry={`/predictions/${prediction_id}`} />;
  if (!r.data) notFound();
  const { prediction: p, target: t, settlements, validity: v } = r.data;
  const probs = (p.probabilities ?? null) as Record<string, number> | null;
  const scenarios = (p.scenarios ?? null) as { outcome: string; label: string }[] | null;
  const cond = (t?.condition ?? null) as { condition_outcome?: string; trigger_deadline_at?: string; inner_target_id?: string } | null;
  return (
    <main>
      <h1>
        {TARGET_LABEL[p.target_row_id] ?? (t ? `${label(TRACK_LABEL, t.track)} · ${label(TARGET_LABEL, t.target_id)}` : p.target_row_id)} <small className="muted">{p.prediction_id}</small>
      </h1>
      {v?.display_state === "superseded" && v.superseded_by && (
        <p className="banner" data-testid="superseded-banner">
          此预测已被新版替代（只读保留，不参与当前显示）。<Link href={`/predictions/${v.superseded_by}`}>查看新版 {v.superseded_by} →</Link>
        </p>
      )}
      {v?.display_state === "expired" && (
        <p className="banner warn" data-testid="expired-banner">
          已过有效期（{etDateTime(p.valid_until ?? null)}），等待结算。
        </p>
      )}
      {p.supersedes_prediction_id && (
        <p className="muted" data-testid="supersedes-note">
          修订自 <Link href={`/predictions/${p.supersedes_prediction_id}`}>{p.supersedes_prediction_id}</Link>
        </p>
      )}
      <section className={v?.display_state === "superseded" ? "card superseded" : "card"}>
        <dl className="kv">
          <dt>显示</dt>
          <dd>
            <DisplayState v={v} />
          </dd>
          <dt>证券</dt>
          <dd>{p.security_id}</dd>
          <dt>状态</dt>
          <dd>
            {label(STATUS_LABEL, p.status)}
            {p.abstain_reason ? `（${p.abstain_reason}）` : ""}
          </dd>
          <dt>发布 / 窗口结束</dt>
          <dd>
            {etDateTime(p.published_at ?? null)} → {etDateTime(p.target_end_at ?? null)}
          </dd>
          <dt>抽样</dt>
          <dd>
            {p.sampling_rule} · {p.is_primary ? "主评分" : "非主评分"} · {p.display_tier}
          </dd>
          {probs && (
            <>
              <dt>概率</dt>
              <dd>
                {Object.entries(probs)
                  .map(([k, v]) => `${label(CLASS_LABEL, k)} ${(v * 100).toFixed(0)}%`)
                  .join(" · ")}
              </dd>
            </>
          )}
        </dl>
      </section>
      {t && t.track !== "stock_reaction" && (
        <section className="card" data-testid="event-question" style={{ marginTop: "0.6rem" }}>
          <h2 style={{ marginTop: 0 }}>{label(TRACK_LABEL, t.track)}</h2>
          <dl className="kv">
            {t.question && (
              <>
                <dt>问题</dt>
                <dd>{t.question}</dd>
                <dt>截止</dt>
                <dd>{etDateTime(t.deadline_at ?? null)}（按首个官方公开确认时间判定）</dd>
                <dt>确认来源</dt>
                <dd>{(t.confirm_sources ?? []).join("、") || "—"}</dd>
              </>
            )}
            {cond && (
              <>
                <dt>条件</dt>
                <dd>
                  若 {label(CLASS_LABEL, cond.condition_outcome)}，则 {label(TARGET_LABEL, cond.inner_target_id)}（触发后首个同步合格报价起算）
                </dd>
                <dt>触发截止</dt>
                <dd>{etDateTime(cond.trigger_deadline_at ?? null)}；期限内未触发 → 未触发，不计入命中率，只计触发率</dd>
              </>
            )}
            {scenarios && (
              <>
                <dt>情景</dt>
                <dd>{scenarios.map((x) => x.label).join(" / ")}</dd>
              </>
            )}
          </dl>
        </section>
      )}
      <h2>锁定输入</h2>
      <pre className="card" style={{ overflowX: "auto" }}>
        {JSON.stringify(p.locked, null, 2)}
      </pre>
      <h2>结算版本</h2>
      {settlements.length === 0 ? (
        <p className="muted">尚未结算。</p>
      ) : (
        <ul>
          {settlements.map((s) => (
            <li key={s.settlement_id}>
              v{s.settlement_version}
              {s.is_reporting_version ? "（报告版）" : ""}：
              {s.outcome_class
                ? label(CLASS_LABEL, s.outcome_class)
                : s.triggered === false
                  ? "未触发"
                  : (s.invalid_reason ?? "—")}
              {s.relative_return_pp != null ? `，相对 ${pp(s.relative_return_pp)}` : ""} · {etDateTime(s.settled_at)}
              {(s.public_confirmation_at || s.legal_effective_at) && (
                <>
                  <br />
                  公开确认 {etDateTime(s.public_confirmation_at ?? null)} · 法律生效 {etDateTime(s.legal_effective_at ?? null)}
                </>
              )}
              {s.triggered && (
                <>
                  <br />
                  触发于 {etDateTime(s.triggered_at ?? null)}
                </>
              )}
              <br />
              <small className="muted">{s.reason_text}</small>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
