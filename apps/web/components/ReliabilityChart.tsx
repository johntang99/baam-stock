// Reliability diagram (DP 3.04 / MP §2.2 validation overview): per class, binned forecast probability (x) vs observed frequency (y),
// candidate and comparator, with the diagonal as perfect calibration. Point titles give the numbers; the table below
// carries the same data (identity is never colour alone: legend + markers of different shape).
interface Pt {
  bin: number;
  forecast: number;
  observed: number;
  n: number;
}
type Curve = Record<string, Pt[]>;

const W = 220;
const H = 220;
const P = 28;
const x = (v: number) => P + v * (W - 2 * P);
const y = (v: number) => H - P - v * (H - 2 * P);
const CLS: Record<string, string> = { outperform: "Outperform", flat: "Flat", underperform: "Underperform" };

function Panel({ cls, cand, comp }: { cls: string; cand: Pt[]; comp: Pt[] }) {
  return (
    <figure style={{ margin: 0 }} data-testid={`reliability-${cls}`}>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={`${CLS[cls] ?? cls} calibration curve`}>
        <line className="grid" x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="var(--line)" strokeDasharray="4 3" />
        <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(0)} stroke="var(--muted)" />
        <line x1={x(0)} y1={y(0)} x2={x(0)} y2={y(1)} stroke="var(--muted)" />
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <text x={x(v)} y={H - 8} fontSize="10" textAnchor="middle" fill="var(--muted)">
              {v}
            </text>
            <text x={10} y={y(v) + 3} fontSize="10" textAnchor="middle" fill="var(--muted)">
              {v}
            </text>
          </g>
        ))}
        {([
          [comp, "#f47230", "comparator"],
          [cand, "#257de0", "candidate"],
        ] as const).map(([pts, color, who]) => (
          <g key={who}>
            <polyline fill="none" stroke={color} strokeWidth={2} points={pts.map((p) => `${x(p.forecast)},${y(p.observed)}`).join(" ")} />
            {pts.map((p) =>
              who === "candidate" ? (
                <circle key={p.bin} cx={x(p.forecast)} cy={y(p.observed)} r={4} fill={color} stroke="#fff" strokeWidth={2}>
                  <title>{`Candidate · forecast ${p.forecast} · actual ${p.observed} · n=${p.n}`}</title>
                </circle>
              ) : (
                <rect key={p.bin} x={x(p.forecast) - 4} y={y(p.observed) - 4} width={8} height={8} fill={color} stroke="#fff" strokeWidth={2}>
                  <title>{`Comparator · forecast ${p.forecast} · actual ${p.observed} · n=${p.n}`}</title>
                </rect>
              ),
            )}
          </g>
        ))}
      </svg>
      <figcaption className="muted">{CLS[cls] ?? cls}: x = forecast probability, y = observed frequency; dashed line = perfect calibration</figcaption>
    </figure>
  );
}

export function ReliabilityChart({ candidate, comparator }: { candidate: Curve; comparator: Curve }) {
  const classes = Object.keys(candidate);
  return (
    <div data-testid="reliability">
      <p className="fva-legend">
        <span style={{ color: "#257de0" }}>● Candidate</span> <span style={{ color: "#f47230" }}>■ Comparator</span>
      </p>
      <div className="row" style={{ flexWrap: "wrap", gap: "1rem" }}>
        {classes.map((c) => (
          <Panel key={c} cls={c} cand={candidate[c] ?? []} comp={comparator[c] ?? []} />
        ))}
      </div>
      <details>
        <summary>Table view</summary>
        <div className="table-wrap">
          <table data-testid="reliability-table">
            <thead>
              <tr>
                <th>Class</th>
                <th>Model</th>
                <th>Forecast</th>
                <th>Actual</th>
                <th>n</th>
              </tr>
            </thead>
            <tbody>
              {classes.flatMap((c) =>
                ([
                  ["Candidate", candidate[c] ?? []],
                  ["Comparator", comparator[c] ?? []],
                ] as const).flatMap(([who, pts]) =>
                  pts.map((p) => (
                    <tr key={`${c}-${who}-${p.bin}`}>
                      <td>{CLS[c] ?? c}</td>
                      <td>{who}</td>
                      <td className="num">{p.forecast}</td>
                      <td className="num">{p.observed}</td>
                      <td className="num">{p.n}</td>
                    </tr>
                  )),
                ),
              )}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
