import Link from "next/link";

import { attempt, Empty, Failed } from "@/components/States";
import { DisplayState, rowClass } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { HORIZON_TARGETS } from "@/lib/data/types";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Predictions list (DP 2.07, 2.22; DP 5.09 短线 / 中期 tabs): filter by target and status; viewers see only the displayable tiers (RLS).
// Each row shows its derived display state; a superseded one is greyed out and links to the new version.
export default async function Predictions({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const { db } = await pageContext(Promise.resolve(sp));
  const target = first(sp.target_id);
  const status = first(sp.status);
  const horizon = first(sp.horizon) === "mid" ? "mid" : "short";
  const targets = horizon === "mid" ? [...HORIZON_TARGETS] : ["regular_60m", "regular_60m_move", "regular_to_close", "next_regular_session"];
  const r = await attempt(async () => {
    const list = await db.predictions({ target_id: target && targets.includes(target) ? target : undefined, status, horizon, limit: 100 });
    return { list, vs: await db.validity(list.map((p) => p.prediction_id)) };
  });
  return (
    <main>
      <h1>预测</h1>
      <p className="row" data-testid="horizon-tabs">
        {(["short", "mid"] as const).map((h) =>
          h === horizon ? (
            <strong key={h}>{h === "short" ? "短线" : "中期"}</strong>
          ) : (
            <Link key={h} href={h === "short" ? "/predictions" : "/predictions?horizon=mid"}>
              {h === "short" ? "短线" : "中期"}
            </Link>
          ),
        )}
      </p>
      {horizon === "mid" && (
        <p className="muted" data-testid="horizon-note">
          中期目标：下 1 / 5 / 20 个交易日相对同行篮子的表现，按官方收盘价结算，每个交易日 16:30 ET 发布。未通过门槛（留出 ≥ 2 年、影子 ≥ 3 个月）前只在内部显示；20 日目标每年只有约 12 个独立样本，只在内部展示，不用于买卖信号。
        </p>
      )}
      <form className="row" method="get">
        {horizon === "mid" && <input type="hidden" name="horizon" value="mid" />}
        <select name="target_id" defaultValue={target ?? ""} aria-label="目标">
          <option value="">全部目标</option>
          {targets.map((t) => (
            <option key={t} value={t}>
              {TARGET_LABEL[t]}
            </option>
          ))}
        </select>
        <select name="status" defaultValue={status ?? ""} aria-label="状态">
          <option value="">全部状态</option>
          {["published", "settled", "abstained", "unsettleable"].map((x) => (
            <option key={x} value={x}>
              {STATUS_LABEL[x]}
            </option>
          ))}
        </select>
        <button type="submit" className="small">
          筛选
        </button>
      </form>
      {!r.ok ? (
        <Failed error={r.error} retry="/predictions" />
      ) : r.data.list.length === 0 ? (
        <Empty>没有符合条件的预测。</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="predictions-table">
            <thead>
              <tr>
                <th>预测</th>
                <th>证券</th>
                <th>目标</th>
                <th>发布</th>
                <th>状态</th>
                <th>显示</th>
                <th>判断</th>
                <th>主评分</th>
              </tr>
            </thead>
            <tbody>
              {r.data.list.map((p) => (
                <tr key={p.prediction_id} className={rowClass(r.data.vs[p.prediction_id])} data-testid={`row-${p.prediction_id}`}>
                  <td>
                    <Link href={`/predictions/${p.prediction_id}`}>{p.prediction_id}</Link>
                  </td>
                  <td>{p.security_id}</td>
                  <td>{label(TARGET_LABEL, p.target_row_id)}</td>
                  <td>{etDateTime(p.published_at ?? null)}</td>
                  <td>{label(STATUS_LABEL, p.status)}</td>
                  <td>
                    <DisplayState v={r.data.vs[p.prediction_id]} />
                  </td>
                  <td>{p.predicted_class ? label(CLASS_LABEL, p.predicted_class) : (p.abstain_reason ?? "—")}</td>
                  <td>{p.is_primary ? "是" : "否"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
