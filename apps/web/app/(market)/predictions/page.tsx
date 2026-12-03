import Link from "next/link";

import { attempt, Empty, Failed } from "@/components/States";
import { DisplayState, rowClass } from "@/components/Validity";
import { CLASS_LABEL, etDateTime, label, STATUS_LABEL, TARGET_LABEL } from "@/lib/format";
import { HORIZON_TARGETS } from "@/lib/data/types";
import { first, pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// Predictions list (DP 2.07, 2.22; DP 5.09 short-term / mid-term tabs): filter by target and status; viewers see only the displayable tiers (RLS).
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
      <h1>
        Predictions <span className="zh" lang="zh-CN">预测</span>
      </h1>
      <p className="row" data-testid="horizon-tabs">
        {(["short", "mid"] as const).map((h) =>
          h === horizon ? (
            <strong key={h}>{h === "short" ? "Short-term" : "Mid-term"}</strong>
          ) : (
            <Link key={h} href={h === "short" ? "/predictions" : "/predictions?horizon=mid"}>
              {h === "short" ? "Short-term" : "Mid-term"}
            </Link>
          ),
        )}
      </p>
      {horizon === "mid" && (
        <p className="muted" data-testid="horizon-note">
          Mid-term targets: performance vs the peer basket over the next 1 / 5 / 20 trading days, settled on the official close and published at 16:30 ET each trading day. Internal only until they pass the gate (≥ 2 years held out, ≥ 3 months in shadow). The 20-day target has only about 12 independent samples a year, so it stays internal only and is not used for trade signals.
        </p>
      )}
      <form className="row" method="get">
        {horizon === "mid" && <input type="hidden" name="horizon" value="mid" />}
        <select name="target_id" defaultValue={target ?? ""} aria-label="Target">
          <option value="">All targets</option>
          {targets.map((t) => (
            <option key={t} value={t}>
              {TARGET_LABEL[t]}
            </option>
          ))}
        </select>
        <select name="status" defaultValue={status ?? ""} aria-label="Status">
          <option value="">All statuses</option>
          {["published", "settled", "abstained", "unsettleable"].map((x) => (
            <option key={x} value={x}>
              {STATUS_LABEL[x]}
            </option>
          ))}
        </select>
        <button type="submit" className="small">
          Filter
        </button>
      </form>
      {!r.ok ? (
        <Failed error={r.error} retry="/predictions" />
      ) : r.data.list.length === 0 ? (
        <Empty>No predictions match these filters.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="predictions-table">
            <thead>
              <tr>
                <th>Prediction</th>
                <th>Security</th>
                <th>Target</th>
                <th>Published</th>
                <th>Status</th>
                <th>Display</th>
                <th>Call</th>
                <th>Primary score</th>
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
                  <td>{p.is_primary ? "Yes" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
