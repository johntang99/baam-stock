// Calibration by schedule slot (DP 3.15; MP §7.1 ③; AC-55): small multiples, one panel per slot, top-class forecast
// probability (x, bin mean) vs observed hit rate (y) with the diagonal as perfect calibration. A flagged slot is named
// in its panel title (never colour alone); every point has a tooltip and the table below carries the same numbers.
import type { SlotCalibration as Cal } from "@/lib/data/backoffice-types";
import { SLOT_LABEL } from "@/lib/data/backoffice-types";

const W = 180;
const H = 180;
const P = 26;
const sx = (v: number) => P + ((v - 0.3) / 0.6) * (W - 2 * P); // 0.3 .. 0.9: the range top-class probabilities use
const sy = (v: number) => H - P - ((v - 0.1) / 0.8) * (H - 2 * P); // 0.1 .. 0.9
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

function Panel({ c, flagged }: { c: Cal; flagged: boolean }) {
  const pts = c.bins.filter((b) => b.mean_forecast != null && b.observed != null);
  const name = SLOT_LABEL[c.slot] ?? c.slot;
  return (
    <figure style={{ margin: 0 }} data-testid={`slotcal-${c.slot}`}>
      <figcaption style={{ fontSize: "0.85rem" }}>
        <strong>{name}</strong> · n {c.n} · gap {c.gap == null ? "—" : c.gap.toFixed(3)}
        {flagged && (
          <span className="badge bad" data-testid={`slotcal-${c.slot}-flag`}>
            {" "}
            Calibration off
          </span>
        )}
        {!c.enough && <span className="muted"> · insufficient sample</span>}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={`${name} slot calibration curve: forecast probability vs actual hit rate`}>
        <line x1={sx(0.3)} y1={sy(0.3)} x2={sx(0.9)} y2={sy(0.9)} stroke="var(--line)" strokeDasharray="4 3" />
        <line x1={sx(0.3)} y1={sy(0.1)} x2={sx(0.9)} y2={sy(0.1)} stroke="var(--muted)" strokeWidth={1} />
        <line x1={sx(0.3)} y1={sy(0.1)} x2={sx(0.3)} y2={sy(0.9)} stroke="var(--muted)" strokeWidth={1} />
        {[0.3, 0.6, 0.9].map((v) => (
          <text key={`x${v}`} x={sx(v)} y={H - 8} fontSize="10" textAnchor="middle" fill="var(--muted)">
            {v}
          </text>
        ))}
        {[0.1, 0.5, 0.9].map((v) => (
          <text key={`y${v}`} x={11} y={sy(v) + 3} fontSize="10" textAnchor="middle" fill="var(--muted)">
            {v}
          </text>
        ))}
        <polyline
          fill="none"
          stroke="#257de0"
          strokeWidth={2}
          points={pts.map((b) => `${sx(clamp(b.mean_forecast!, 0.3, 0.9))},${sy(clamp(b.observed!, 0.1, 0.9))}`).join(" ")}
        />
        {pts.map((b) => (
          <circle
            key={b.p_low}
            cx={sx(clamp(b.mean_forecast!, 0.3, 0.9))}
            cy={sy(clamp(b.observed!, 0.1, 0.9))}
            r={4.5}
            fill="#257de0"
            stroke="var(--bg)"
            strokeWidth={2}
            data-testid={`slotcal-${c.slot}-pt`}
          >
            <title>{`${name} · forecast ${(b.mean_forecast! * 100).toFixed(0)}% · actual ${(b.observed! * 100).toFixed(0)}% · n ${b.n}`}</title>
          </circle>
        ))}
      </svg>
    </figure>
  );
}

export function SlotCalibration({ slots, flagged }: { slots: Cal[]; flagged: Set<string> }) {
  return (
    <div data-testid="slot-calibration">
      <div className="row" style={{ gap: "1rem", flexWrap: "wrap", alignItems: "flex-start" }}>
        {slots.map((c) => (
          <Panel key={c.slot} c={c} flagged={flagged.has(c.slot)} />
        ))}
      </div>
      <p className="muted" style={{ fontSize: "0.8rem" }}>
        Dashed line = perfect calibration; points below it = forecast probability too high (overconfident).
      </p>
      <details data-testid="slot-calibration-table">
        <summary>Table (slot × probability bin)</summary>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Slot</th>
                <th>Bin</th>
                <th>n</th>
                <th>Mean forecast</th>
                <th>Actual hit rate</th>
              </tr>
            </thead>
            <tbody>
              {slots.flatMap((c) =>
                c.bins.map((b) => (
                  <tr key={`${c.slot}-${b.p_low}`}>
                    <td>{SLOT_LABEL[c.slot] ?? c.slot}</td>
                    <td>
                      {b.p_low.toFixed(1)}–{b.p_high.toFixed(1)}
                    </td>
                    <td>{b.n}</td>
                    <td>{b.mean_forecast == null ? "—" : `${(b.mean_forecast * 100).toFixed(0)}%`}</td>
                    <td>{b.observed == null ? "—" : `${(b.observed * 100).toFixed(0)}%`}</td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
