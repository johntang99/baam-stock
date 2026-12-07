import { etDateTime, label, pp, TARGET_LABEL } from "@/lib/format";
import { bounds, isInside, type MoveRangeTarget, nominal } from "@/lib/moverange";

const range = (q: Record<string, number> | null) => {
  const b = q ? bounds(q) : null;
  return b ? `${pp(b.lo)} to ${pp(b.hi)}` : "—";
};

// Expected move (OQ-106): the mv-0.1 shadow range per daily horizon and how settled outcomes landed. Research view
// for researcher+; shadow forecasts are "model in validation", not the main forecast and not scored with it.
export function MoveRangeCard({ targets }: { targets: MoveRangeTarget[] }) {
  const settled = targets
    .flatMap((t) => t.settled.map((r) => ({ t, r })))
    .sort((a, b) => String(b.r.published_at ?? "").localeCompare(String(a.r.published_at ?? "")))
    .slice(0, 10);
  return (
    <section className="card" data-testid="move-range-card">
      <div className="mrow">
        <h2>Expected move</h2>
        <span className="chip">research shadow · model in validation · not a trade signal</span>
      </div>
      {targets.length === 0 ? (
        <p className="muted">No move-size ranges for this stock yet (16:30 shadow forecasts, researcher access needed).</p>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Horizon</th>
                  <th>Likely range vs peer basket</th>
                  <th>Middle</th>
                  <th>Current method</th>
                  <th>Settled inside range</th>
                  <th>Published</th>
                </tr>
              </thead>
              <tbody>
                {targets.map((t) => {
                  const b = bounds(t.latest.quantiles);
                  const nom = nominal(t.latest.quantiles);
                  return (
                    <tr key={t.target_row_id} data-testid={`move-${t.target_row_id}`}>
                      <td>{label(TARGET_LABEL, t.target_row_id)}</td>
                      <td className="num">{range(t.latest.quantiles)}</td>
                      <td className="num">{pp(b?.mid)}</td>
                      <td className="num muted">{range(t.latest.reference)}</td>
                      <td className="num" data-testid={`move-cover-${t.target_row_id}`}>
                        {t.settled.length ? `${t.inside} of ${t.settled.length}` : "none settled yet"}
                        {nom !== null && <span className="muted small"> (aim {Math.round(nom * 100)}%)</span>}
                      </td>
                      <td>{etDateTime(t.latest.published_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {settled.length > 0 && (
            <>
              <h3>Recent outcomes</h3>
              <div className="table-wrap">
                <table data-testid="move-settled">
                  <thead>
                    <tr>
                      <th>Published</th>
                      <th>Horizon</th>
                      <th>Range</th>
                      <th>Actual vs basket</th>
                      <th>Inside</th>
                    </tr>
                  </thead>
                  <tbody>
                    {settled.map(({ t, r }) => {
                      const ok = isInside(r);
                      return (
                        <tr key={r.prediction_id} data-testid={`move-row-${r.prediction_id}`}>
                          <td>{etDateTime(r.published_at)}</td>
                          <td>{label(TARGET_LABEL, t.target_row_id)}</td>
                          <td className="num">{range(r.quantiles)}</td>
                          <td className="num">{pp(r.actual_pp)}</td>
                          <td>
                            <span className={`badge ${ok ? "ok" : "warn"}`}>{ok ? "Inside" : "Outside"}</span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
      <p className="small muted">
        Relative to the peer basket, in percentage points: the stock should end inside the range about 8 times in 10. &quot;Current
        method&quot; is the volatility-only range the main forecasts use. These shadow ranges are tested, not yet trusted.
      </p>
    </section>
  );
}
