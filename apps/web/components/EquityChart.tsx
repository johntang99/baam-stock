// Equity curve of one book (DP 6.09): backtest or paper, one series per panel (the title names it, so no legend),
// a recessive start line at 1.0, the last value labelled directly, a tooltip on every point and a table view.
import type { SignalPerformance } from "contracts";

const W = 520;
const H = 160;
const P = { l: 44, r: 64, t: 12, b: 22 };

export function EquityChart({ title, rows, testId }: { title: string; rows: SignalPerformance[]; testId: string }) {
  if (rows.length === 0) return <p className="muted">{title}: no data yet.</p>;
  const eq = rows.map((r) => Number(r.equity));
  const lo = Math.min(1, ...eq);
  const hi = Math.max(1, ...eq);
  const pad = (hi - lo) * 0.1 || 0.001;
  const x = (i: number) => P.l + (i / Math.max(1, rows.length - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (v - (lo - pad)) / (hi - lo + 2 * pad)) * (H - P.t - P.b);
  const last = eq[eq.length - 1];
  const pct = (v: number) => `${((v - 1) * 100).toFixed(2)}%`;
  const maxDd = Math.min(...rows.map((r) => Number(r.drawdown)));
  return (
    <figure style={{ margin: 0 }} data-testid={testId}>
      <figcaption style={{ fontSize: "0.85rem" }}>
        <strong>{title}</strong> · {rows.length} trading days · cumulative {pct(last)} · max drawdown {(maxDd * 100).toFixed(2)}%
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ maxWidth: W }} role="img" aria-label={`${title}: equity curve, cumulative ${pct(last)}`}>
        <line x1={P.l} x2={W - P.r} y1={y(1)} y2={y(1)} stroke="var(--line)" strokeDasharray="4 3" />
        <text x={P.l - 6} y={y(1) + 3} fontSize="10" textAnchor="end" fill="var(--muted)">
          1.00
        </text>
        <text x={P.l} y={H - 6} fontSize="10" fill="var(--muted)">
          {rows[0].session_date}
        </text>
        <text x={W - P.r} y={H - 6} fontSize="10" textAnchor="end" fill="var(--muted)">
          {rows[rows.length - 1].session_date}
        </text>
        <polyline fill="none" stroke="#257de0" strokeWidth={2} points={eq.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />
        {rows.map((r, i) => (
          <circle key={r.session_date} cx={x(i)} cy={y(eq[i])} r={6} fill="transparent" data-testid={`${testId}-pt`}>
            <title>{`${r.session_date} · equity ${eq[i].toFixed(4)} · day ${(Number(r.daily_net_return) * 1e4).toFixed(1)}bp · open ${r.n_open}`}</title>
          </circle>
        ))}
        <circle cx={x(eq.length - 1)} cy={y(last)} r={4} fill="#257de0" stroke="var(--bg)" strokeWidth={2} />
        <text x={x(eq.length - 1) + 8} y={y(last) + 4} fontSize="11" fill="var(--fg)">
          {pct(last)}
        </text>
      </svg>
      <details data-testid={`${testId}-table`}>
        <summary>Table</summary>
        <div className="table-wrap" style={{ maxHeight: "16rem", overflow: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Trading day</th>
                <th>Daily net return</th>
                <th>Equity</th>
                <th>Drawdown</th>
                <th>Open positions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.session_date}>
                  <td>{r.session_date}</td>
                  <td>{(Number(r.daily_net_return) * 1e4).toFixed(1)}bp</td>
                  <td>{Number(r.equity).toFixed(4)}</td>
                  <td>{(Number(r.drawdown) * 100).toFixed(2)}%</td>
                  <td>{r.n_open}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
