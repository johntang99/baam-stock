import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { TagForm } from "@/components/BackOfficeForms";
import { SlotCalibration } from "@/components/SlotCalibration";
import { attempt, Empty, Failed } from "@/components/States";
import { ci, denied, num, pct } from "@/lib/admin-page";
import type { FvaTarget, GroupRow, ReportFlag, SlotCalibration as Cal } from "@/lib/data/backoffice-types";
import { CAUSE_LABEL, FOLLOW_UP_LABEL, SLOT_LABEL } from "@/lib/data/backoffice-types";
import { etDateTime, label } from "@/lib/format";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const DIM_LABEL: Record<string, string> = { slot: "按槽位", security: "按证券", regime: "按行情状态" };
const REGIME: Record<string, string> = { low_vol: "低波动", normal_vol: "常态", high_vol: "高波动" };
const groupName = (dim: string, key: string) => (dim === "slot" ? (SLOT_LABEL[key] ?? key) : dim === "regime" ? (REGIME[key] ?? key) : key);

function Groups({ dim, rows, direction }: { dim: string; rows: GroupRow[]; direction: boolean }) {
  return (
    <div className="table-wrap">
      <table data-testid={`groups-${dim}`}>
        <thead>
          <tr>
            <th>{DIM_LABEL[dim] ?? dim}</th>
            <th>已结算</th>
            {direction && <th>命中率</th>}
            {direction && <th>Brier</th>}
            {direction && <th>BSS</th>}
            <th>p80 覆盖</th>
            <th>p90 覆盖</th>
            <th>平均宽度</th>
            <th>{direction ? "自信度 − 命中" : "|实际| − p50"}</th>
            <th>95% 区间</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.key} data-testid={`group-${dim}-${g.key}`} className={g.flags?.length ? "flagged" : undefined}>
              <td>{groupName(dim, g.key)}</td>
              <td>
                {g.n_settled}
                {!g.enough && <span className="muted"> · 样本不足</span>}
              </td>
              {direction && <td>{pct(g.hit_rate)}</td>}
              {direction && <td>{num(g.brier)}</td>}
              {direction && <td>{num(g.bss_class_frequency)}</td>}
              <td>{pct(g.coverage_p80)}</td>
              <td>{pct(g.coverage_p90)}</td>
              <td>{g.mean_width_pp == null ? "—" : `${g.mean_width_pp.toFixed(2)}pp`}</td>
              <td>{num(g.residual)}</td>
              <td>{ci(g.residual_ci95)}</td>
              <td>
                {(g.flags ?? []).map((f) => (
                  <span key={f} className="badge bad" data-testid={`flag-${dim}-${g.key}-${f}`}>
                    {f === "calibration_gap" ? "校准偏离" : "系统性偏差"}
                  </span>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// 研发后台 · 预测对照 (DP 3.15; MP §7.1 ②–⑤; D-44; AC-55): grouped accuracy, calibration by slot, residuals, the drift
// checks with their recalibration candidate (shadow only) and the large-error review queue. Everything here reads
// settled forecasts; nothing changes a published forecast or deploys a model.
export default async function Fva({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/fva");
  if (no) return no;
  const sp = await searchParams;
  const target: FvaTarget = first(sp.target) === "regular_60m_move" ? "regular_60m_move" : "regular_60m";
  const r = await attempt(() => db.fvaBackOffice(target));
  if (!r.ok) return <Failed error={r.error} retry="/admin/fva" />;
  if (!r.data)
    return (
      <main>
        <h1>预测对照</h1>
        <AdminNav current="/admin/fva" />
        <Empty>还没有报表。</Empty>
      </main>
    );
  const { report, drift, queue } = r.data;
  const direction = target === "regular_60m";
  const groups = (report?.groups ?? {}) as Record<string, GroupRow[]>;
  const flags = (report?.flags ?? []) as unknown as ReportFlag[];
  const cal = (report?.calibration_by_slot ?? []) as unknown as Cal[];
  const flaggedSlots = new Set(flags.filter((f) => f.dim === "slot" && f.kind === "calibration_gap").map((f) => f.key));
  const latest = drift[0];
  return (
    <main>
      <h1>预测对照</h1>
      <AdminNav current="/admin/fva" />
      <p className="row" data-testid="fva-target">
        {(["regular_60m", "regular_60m_move"] as const).map((t) =>
          t === target ? (
            <strong key={t}>{t === "regular_60m" ? "方向（regular_60m）" : "预期波动（regular_60m_move）"}</strong>
          ) : (
            <Link key={t} href={`/admin/fva?target=${t}`}>
              {t === "regular_60m" ? "方向（regular_60m）" : "预期波动（regular_60m_move）"}
            </Link>
          ),
        )}
      </p>
      {!report ? (
        <Empty>还没有报表（每个交易日收盘后由 fva_daily 生成）。</Empty>
      ) : (
        <>
          <p className="muted" data-testid="fva-report-meta">
            报表 {report.report_id} · 截至 {etDateTime(report.as_of)} · 近 {report.window_sessions} 个交易日的主评分（时刻表）预测 · {report.config_version} · 模型{" "}
            {report.model_version_ids.join("、")} · 样本 &lt; 30 的分组只报数量、不下结论
          </p>
          <h2>需要关注</h2>
          {flags.length === 0 ? (
            <Empty>没有被标记的分组。</Empty>
          ) : (
            <ul data-testid="fva-flags">
              {flags.map((f) => (
                <li key={`${f.dim}-${f.key}-${f.kind}`} data-testid={`fva-flag-${f.dim}-${f.key}`}>
                  <strong>
                    {DIM_LABEL[f.dim]} {groupName(f.dim, f.key)}
                  </strong>{" "}
                  · {f.kind === "calibration_gap" ? `校准偏离 ${num(f.calibration_gap)}` : `系统性偏差 ${num(f.residual)}（95% 区间 ${ci(f.residual_ci95)}，不含 0）`} · n {f.n}
                </li>
              ))}
            </ul>
          )}
          {direction && cal.length > 0 && (
            <>
              <h2>按槽位校准曲线</h2>
              <SlotCalibration slots={cal} flagged={flaggedSlots} />
            </>
          )}
          <h2>分组准确率与残差</h2>
          {(["slot", "security", "regime"] as const).map((d) => (groups[d]?.length ? <Groups key={d} dim={d} rows={groups[d]} direction={direction} /> : null))}
        </>
      )}
      <h2>漂移检查</h2>
      {!latest ? (
        <Empty>还没有漂移检查。</Empty>
      ) : (
        <section data-testid="drift">
          <p>
            <span className={`badge ${latest.result === "drift" ? "bad" : latest.result === "ok" ? "ok" : ""}`} data-testid="drift-result">
              {label({ ok: "正常", drift: "漂移", insufficient: "样本不足" }, latest.result)}
            </span>{" "}
            近 {String((latest.recent as { n_sessions?: number }).n_sessions ?? "—")} 个交易日 {latest.metric}{" "}
            {num((latest.recent as { value?: number }).value)} vs {String((latest.reference as { source?: string }).source)}{" "}
            {num((latest.reference as { value?: number }).value)} · 差 {num(latest.diff)} · 95% 区间 {ci(latest.ci95)} · {etDateTime(latest.as_of)}
          </p>
          {latest.alert_id && <p data-testid="drift-alert">已开 drift 告警 {latest.alert_id}（运营 · 告警）。</p>}
          {latest.recalibration_model_version_id && (
            <p data-testid="drift-recal">
              重拟合的校准作为新模型版本 <strong>{latest.recalibration_model_version_id}</strong> 进入影子测试（<Link href="/admin/shadow">影子测试</Link>
              ）；线上模型不变，须影子 ≥ 20 个交易日、评估达标并由审核人批准后才可能上线。
            </p>
          )}
          {(latest.by_group as unknown as { dim: string; key: string; diff: number | null; ci95: number[] | null; flagged: boolean }[]).length > 0 && (
            <ul data-testid="drift-groups">
              {(latest.by_group as unknown as { dim: string; key: string; diff: number | null; ci95: number[] | null; flagged: boolean }[]).map((x) => (
                <li key={`${x.dim}-${x.key}`} data-testid={`drift-${x.dim}-${x.key}`}>
                  {DIM_LABEL[x.dim]} {groupName(x.dim, x.key)} · 差 {num(x.diff)} · {ci(x.ci95)}
                  {x.flagged && <span className="badge bad"> 恶化</span>}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {direction && (
        <>
          <h2>大误差复盘队列</h2>
          {queue.length === 0 ? (
            <Empty>队列为空。</Empty>
          ) : (
            <ul data-testid="review-queue">
              {queue.map(({ item, latest: t, n_reviews }) => {
                const d = item.detail as { flags?: Record<string, number>; predicted_class?: string; outcome_class?: string; explanation_summary?: string; snapshot_id?: string };
                return (
                  <li key={item.item_id} data-testid={`review-${item.item_id}`}>
                    <strong>{item.security_id}</strong> · {item.session_date} {SLOT_LABEL[item.schedule_slot_id ?? ""] ?? item.schedule_slot_id ?? ""} ·{" "}
                    {item.reason === "outside_p80" ? "落在 p10–p90 之外" : "高置信度未命中"}
                    {d.flags?.confident_miss != null && ` · 最高概率 ${(d.flags.confident_miss * 100).toFixed(0)}%`} · 预测 {d.predicted_class ?? "—"} / 实际 {d.outcome_class ?? "—"}
                    <br />
                    <span className="muted">{d.explanation_summary}</span>
                    <br />
                    {t ? (
                      <span data-testid={`review-${item.item_id}-tag`}>
                        已标记：{CAUSE_LABEL[t.cause]} · 后续 {FOLLOW_UP_LABEL[t.follow_up]} · {t.reviewer}
                        {t.note && ` · ${t.note}`}
                        {n_reviews > 1 && `（共 ${n_reviews} 条）`}
                      </span>
                    ) : (
                      <span className="muted">未标记</span>
                    )}
                    <TagForm itemId={item.item_id} />
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </main>
  );
}
