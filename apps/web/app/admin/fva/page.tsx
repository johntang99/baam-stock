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

const DIM_LABEL: Record<string, string> = { slot: "By slot", security: "By security", regime: "By market regime" };
const REGIME: Record<string, string> = { low_vol: "Low vol", normal_vol: "Normal", high_vol: "High vol" };
const groupName = (dim: string, key: string) => (dim === "slot" ? (SLOT_LABEL[key] ?? key) : dim === "regime" ? (REGIME[key] ?? key) : key);

function Groups({ dim, rows, direction }: { dim: string; rows: GroupRow[]; direction: boolean }) {
  return (
    <div className="table-wrap">
      <table data-testid={`groups-${dim}`}>
        <thead>
          <tr>
            <th>{DIM_LABEL[dim] ?? dim}</th>
            <th>Settled</th>
            {direction && <th>Hit rate</th>}
            {direction && <th>Brier</th>}
            {direction && <th>BSS</th>}
            <th>p80 coverage</th>
            <th>p90 coverage</th>
            <th>Mean width</th>
            <th>{direction ? "Confidence − hit" : "|actual| − p50"}</th>
            <th>95% CI</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.key} data-testid={`group-${dim}-${g.key}`} className={g.flags?.length ? "flagged" : undefined}>
              <td>{groupName(dim, g.key)}</td>
              <td>
                {g.n_settled}
                {!g.enough && <span className="muted"> · insufficient sample</span>}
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
                    {f === "calibration_gap" ? "Calibration off" : "Systematic bias"}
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

// Research admin · forecast vs actual (DP 3.15; MP §7.1 ②–⑤; D-44; AC-55): grouped accuracy, calibration by slot, residuals, the drift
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
        <h1>Forecast vs actual <span className="zh" lang="zh-CN">预测对照</span></h1>
        <AdminNav current="/admin/fva" />
        <Empty>No report yet.</Empty>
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
      <h1>Forecast vs actual <span className="zh" lang="zh-CN">预测对照</span></h1>
      <AdminNav current="/admin/fva" />
      <p className="row" data-testid="fva-target">
        {(["regular_60m", "regular_60m_move"] as const).map((t) =>
          t === target ? (
            <strong key={t}>{t === "regular_60m" ? "Direction (regular_60m)" : "Expected move (regular_60m_move)"}</strong>
          ) : (
            <Link key={t} href={`/admin/fva?target=${t}`}>
              {t === "regular_60m" ? "Direction (regular_60m)" : "Expected move (regular_60m_move)"}
            </Link>
          ),
        )}
      </p>
      {!report ? (
        <Empty>No report yet (fva_daily generates it after each trading day closes).</Empty>
      ) : (
        <>
          <p className="muted" data-testid="fva-report-meta">
            Report {report.report_id} · as of {etDateTime(report.as_of)} · main-score (schedule) forecasts over the last {report.window_sessions} trading days · {report.config_version} · models{" "}
            {report.model_version_ids.join(", ")} · groups with fewer than 30 samples show counts only, no conclusions
          </p>
          <h2>Needs attention</h2>
          {flags.length === 0 ? (
            <Empty>No flagged groups.</Empty>
          ) : (
            <ul data-testid="fva-flags">
              {flags.map((f) => (
                <li key={`${f.dim}-${f.key}-${f.kind}`} data-testid={`fva-flag-${f.dim}-${f.key}`}>
                  <strong>
                    {DIM_LABEL[f.dim]} {groupName(f.dim, f.key)}
                  </strong>{" "}
                  · {f.kind === "calibration_gap" ? `Calibration off ${num(f.calibration_gap)}` : `Systematic bias ${num(f.residual)} (95% CI ${ci(f.residual_ci95)}, excludes 0)`} · n {f.n}
                </li>
              ))}
            </ul>
          )}
          {direction && cal.length > 0 && (
            <>
              <h2>Calibration curves by slot</h2>
              <SlotCalibration slots={cal} flagged={flaggedSlots} />
            </>
          )}
          <h2>Accuracy and residuals by group</h2>
          {(["slot", "security", "regime"] as const).map((d) => (groups[d]?.length ? <Groups key={d} dim={d} rows={groups[d]} direction={direction} /> : null))}
        </>
      )}
      <h2>Drift checks</h2>
      {!latest ? (
        <Empty>No drift checks yet.</Empty>
      ) : (
        <section data-testid="drift">
          <p>
            <span className={`badge ${latest.result === "drift" ? "bad" : latest.result === "ok" ? "ok" : ""}`} data-testid="drift-result">
              {label({ ok: "Normal", drift: "Drift", insufficient: "Insufficient sample" }, latest.result)}
            </span>{" "}
            Last {String((latest.recent as { n_sessions?: number }).n_sessions ?? "—")} trading days {latest.metric}{" "}
            {num((latest.recent as { value?: number }).value)} vs {String((latest.reference as { source?: string }).source)}{" "}
            {num((latest.reference as { value?: number }).value)} · diff {num(latest.diff)} · 95% CI {ci(latest.ci95)} · {etDateTime(latest.as_of)}
          </p>
          {latest.alert_id && <p data-testid="drift-alert">Drift alert opened {latest.alert_id} (Operations · Alerts).</p>}
          {latest.recalibration_model_version_id && (
            <p data-testid="drift-recal">
              The refitted calibration enters shadow testing as new model version <strong>{latest.recalibration_model_version_id}</strong> (<Link href="/admin/shadow">Shadow tests</Link>
              ); the live model is unchanged and can only go live after ≥ 20 shadow trading days, a passing evaluation and reviewer approval.
            </p>
          )}
          {(latest.by_group as unknown as { dim: string; key: string; diff: number | null; ci95: number[] | null; flagged: boolean }[]).length > 0 && (
            <ul data-testid="drift-groups">
              {(latest.by_group as unknown as { dim: string; key: string; diff: number | null; ci95: number[] | null; flagged: boolean }[]).map((x) => (
                <li key={`${x.dim}-${x.key}`} data-testid={`drift-${x.dim}-${x.key}`}>
                  {DIM_LABEL[x.dim]} {groupName(x.dim, x.key)} · diff {num(x.diff)} · {ci(x.ci95)}
                  {x.flagged && <span className="badge bad"> Worse</span>}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {direction && (
        <>
          <h2>Large-error post-mortem review queue</h2>
          {queue.length === 0 ? (
            <Empty>Queue is empty.</Empty>
          ) : (
            <ul data-testid="review-queue">
              {queue.map(({ item, latest: t, n_reviews }) => {
                const d = item.detail as { flags?: Record<string, number>; predicted_class?: string; outcome_class?: string; explanation_summary?: string; snapshot_id?: string };
                return (
                  <li key={item.item_id} data-testid={`review-${item.item_id}`}>
                    <strong>{item.security_id}</strong> · {item.session_date} {SLOT_LABEL[item.schedule_slot_id ?? ""] ?? item.schedule_slot_id ?? ""} ·{" "}
                    {item.reason === "outside_p80" ? "Outside p10–p90" : "High-confidence miss"}
                    {d.flags?.confident_miss != null && ` · top probability ${(d.flags.confident_miss * 100).toFixed(0)}%`} · forecast {d.predicted_class ?? "—"} / actual {d.outcome_class ?? "—"}
                    <br />
                    <span className="muted">{d.explanation_summary}</span>
                    <br />
                    {t ? (
                      <span data-testid={`review-${item.item_id}-tag`}>
                        Tagged: {CAUSE_LABEL[t.cause]} · follow-up {FOLLOW_UP_LABEL[t.follow_up]} · {t.reviewer}
                        {t.note && ` · ${t.note}`}
                        {n_reviews > 1 && ` (${n_reviews} in total)`}
                      </span>
                    ) : (
                      <span className="muted">Not tagged</span>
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
