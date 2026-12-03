"use client";

import { useId, useState } from "react";

import type { ForecastChartModel } from "@/lib/relative";

const W = 720;
const H = 300;
const PAD = { l: 48, r: 92, t: 14, b: 30 };

const fmt = (v: number | null | undefined, unit = "pp") => (v == null || !Number.isFinite(v) ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}${unit}`);

function niceTicks(lo: number, hi: number, n = 5): number[] {
  const span = hi - lo || 1;
  const raw = span / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 1e6) / 1e6);
  return out;
}

/**
 * Daily relative performance (stock % - peer basket %, pp) measured from the base session, with the forecast window
 * shaded, the class thresholds (±threshold_pp) and the p10-p90 interval at the window end. One series in the accent
 * colour, labelled directly; a table view carries every value.
 */
export function RelativeChart({
  model,
  ticker,
  thresholdPp,
  interval,
  settledPp,
}: {
  model: ForecastChartModel;
  ticker: string;
  thresholdPp: number | null;
  interval: { p10?: number; p50?: number; p90?: number } | null;
  settledPp: number | null;
}) {
  const tid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const pts = model.points;
  const xMax = Math.max(pts.length - 1, model.windowEndIdx ?? 0, 1);
  const ys = pts.map((p) => p.rel_pp);
  if (thresholdPp != null) ys.push(thresholdPp, -thresholdPp);
  if (interval?.p10 != null) ys.push(interval.p10);
  if (interval?.p90 != null) ys.push(interval.p90);
  if (settledPp != null) ys.push(settledPp);
  ys.push(0);
  const pad = (Math.max(...ys) - Math.min(...ys)) * 0.08 || 1;
  const lo = Math.min(...ys) - pad;
  const hi = Math.max(...ys) + pad;
  const x = (i: number) => PAD.l + (i / xMax) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.rel_pp).toFixed(1)}`).join("");
  const last = pts.at(-1);
  const xLabels = [0, Math.round((pts.length - 1) / 3), Math.round(((pts.length - 1) * 2) / 3), pts.length - 1].filter((v, i, a) => v >= 0 && a.indexOf(v) === i);
  const ws = model.windowStartIdx;
  const we = model.windowEndIdx;
  const dateAt = (i: number) => (i < pts.length ? pts[i].session_date.slice(5) : `+${i - pts.length + 1} session${i - pts.length + 1 === 1 ? "" : "s"}`);
  const h = hover != null ? pts[hover] : null;
  const desc = `${ticker} relative to its peer basket (pp), measured from the ${model.base} close${
    ws != null && we != null ? `; forecast window from session ${dateAt(ws)} to ${dateAt(we)}` : ""
  }; values in the table view`;
  return (
    <figure className="rel" style={{ margin: 0 }}>
      <div className="chart-legend" aria-hidden="true">
        <span><i className="key" style={{ borderColor: "var(--series-1)" }} />{ticker} minus peer basket</span>
        {ws != null && <span><i className="key area" />Forecast window{interval ? " · p10–p90 at the end" : ""}</span>}
        {thresholdPp != null && <span><i className="key" style={{ borderTop: "1px dashed var(--muted)" }} />Class thresholds ±{thresholdPp.toFixed(2)}pp</span>}
      </div>
      <div style={{ position: "relative" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-labelledby={tid} data-testid="rel-chart">
          <title id={tid}>{desc}</title>
          {niceTicks(lo, hi).map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "axis-zero" : "gridline"} />
              <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="tick">{v > 0 ? `+${v}` : v}</text>
            </g>
          ))}
          {ws != null && we != null && (
            <rect x={x(ws)} y={PAD.t} width={Math.max(2, x(we) - x(ws))} height={H - PAD.t - PAD.b} className="window" data-testid="rel-window" />
          )}
          {thresholdPp != null && (
            <>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(thresholdPp)} y2={y(thresholdPp)} className="vline" />
              <line x1={PAD.l} x2={W - PAD.r} y1={y(-thresholdPp)} y2={y(-thresholdPp)} className="vline" />
              {y(-thresholdPp) - y(thresholdPp) >= 24 ? (
                <>
                  <text x={W - PAD.r + 4} y={y(thresholdPp) + 4} className="tick">Outperform</text>
                  <text x={W - PAD.r + 4} y={y(-thresholdPp) + 4} className="tick">Underperform</text>
                </>
              ) : (
                <text x={W - PAD.r + 4} y={y(0) + 4} className="tick">Flat ±{thresholdPp.toFixed(2)}</text>
              )}
            </>
          )}
          {we != null && interval?.p10 != null && interval?.p90 != null && (
            <g data-testid="rel-band">
              <rect x={x(we) - 5} width={10} y={y(interval.p90)} height={Math.max(1, y(interval.p10) - y(interval.p90))} className="band" />
              {interval.p50 != null && <line x1={x(we) - 8} x2={x(we) + 8} y1={y(interval.p50)} y2={y(interval.p50)} className="band-mid" />}
            </g>
          )}
          <path d={line} className="s-rel" style={{ stroke: "var(--series-1)" }} />
          {last && (
            <>
              <circle cx={x(pts.length - 1)} cy={y(last.rel_pp)} r={4} className="dot" style={{ fill: "var(--series-1)" }} />
              {(
                <text x={x(pts.length - 1) - 6} y={y(last.rel_pp) - 9} textAnchor="end" className="lbl" style={{ fill: "var(--fg)" }}>{fmt(last.rel_pp)}</text>
              )}
            </>
          )}
          {settledPp != null && we != null && we < pts.length && (
            <circle cx={x(we)} cy={y(settledPp)} r={5} className="dot" style={{ fill: "var(--fg)" }} data-testid="rel-settled" />
          )}
          <line x1={x(model.baseIdx)} x2={x(model.baseIdx)} y1={PAD.t} y2={H - PAD.b} className="vline" />
          {xLabels.map((i) => (
            <text key={i} x={x(i)} y={H - 10} textAnchor="middle" className="tick">{dateAt(i)}</text>
          ))}
          {we != null && we >= pts.length && <text x={x(we)} y={H - 10} textAnchor="middle" className="tick">{dateAt(we)}</text>}
          {h && hover != null && <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} className="crosshair" />}
          <rect
            x={PAD.l}
            y={0}
            width={W - PAD.l - PAD.r}
            height={H}
            fill="transparent"
            tabIndex={0}
            aria-label="Move across the chart to read each session"
            onMouseMove={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              const i = Math.round(((e.clientX - r.left) / r.width) * xMax);
              setHover(i >= 0 && i < pts.length ? i : null);
            }}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(pts.length - 1)}
            onBlur={() => setHover(null)}
            onKeyDown={(e) => {
              if (hover == null) return;
              if (e.key === "ArrowLeft" && hover > 0) setHover(hover - 1);
              if (e.key === "ArrowRight" && hover < pts.length - 1) setHover(hover + 1);
            }}
          />
        </svg>
        {h && hover != null && (
          <div className="chart-tip" style={{ left: `${(x(hover) / W) * 100}%` }} role="status">
            <div className="muted">{h.session_date} close</div>
            <div><b>{fmt(h.rel_pp)}</b> <span className="muted">relative</span></div>
            <div className="muted">{ticker} {fmt(h.stock_pct, "%")} · basket {fmt(h.basket_pct, "%")}</div>
          </div>
        )}
      </div>
      <details data-testid="rel-table">
        <summary>Table view</summary>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Session</th>
                <th>{ticker}</th>
                <th>Peer basket</th>
                <th>Relative</th>
              </tr>
            </thead>
            <tbody>
              {pts.map((p) => (
                <tr key={p.session_date}>
                  <td>{p.session_date}{p.session_date === model.base ? " (base)" : ""}</td>
                  <td>{fmt(p.stock_pct, "%")}</td>
                  <td>{fmt(p.basket_pct, "%")}</td>
                  <td>{fmt(p.rel_pp)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
