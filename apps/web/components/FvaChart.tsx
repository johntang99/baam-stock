"use client";
// Forecast vs actual chart (DP 2.25; D-44; AC-54). Two series on one axis (relative return vs the basket, pp, by
// minute after t0): the locked forecast — p50 line with its p10-p90 band — and the actual path. Hover / focus shows
// every series at the nearest minute; the same numbers are in the table view below (accessibility, AC-54).
import { useId, useState } from "react";

type FPoint = { min: number; p10?: number; p50?: number; p90?: number };
type APoint = { min: number; relative_pp: number };

const W = 560;
const H = 220;
const PAD = { l: 44, r: 12, t: 12, b: 28 };
const fmt = (v: number | undefined | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}pp`);

export function FvaChart({ forecast, actual, minutes, title }: { forecast: FPoint[]; actual: APoint[]; minutes: number; title: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const tid = useId();
  const vals = [...forecast.flatMap((p) => [p.p10, p.p50, p.p90]), ...actual.map((p) => p.relative_pp), 0].filter((v): v is number => typeof v === "number");
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const padv = Math.max(0.1, (hi - lo) * 0.1);
  lo -= padv;
  hi += padv;
  const x = (m: number) => PAD.l + (m / minutes) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
  const line = (pts: { m: number; v: number }[]) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.m).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  const band = forecast.filter((p) => p.p10 != null && p.p90 != null);
  const bandPath =
    band.length > 1
      ? `${line(band.map((p) => ({ m: p.min, v: p.p90! })))}L${band
          .slice()
          .reverse()
          .map((p) => `${x(p.min).toFixed(1)},${y(p.p10!).toFixed(1)}`)
          .join("L")}Z`
      : "";
  const p50 = line(forecast.filter((p) => p.p50 != null).map((p) => ({ m: p.min, v: p.p50! })));
  const act = line(actual.map((p) => ({ m: p.min, v: p.relative_pp })));
  const ticks = [lo, 0, hi].map((v) => +v.toFixed(2));
  const mins = [...new Set([...forecast.map((p) => p.min), ...actual.map((p) => p.min)])].sort((a, b) => a - b);
  const at = hover == null ? null : { f: forecast.find((p) => p.min === hover), a: actual.find((p) => p.min === hover) };
  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const m = ((e.clientX - r.left) / r.width) * minutes;
    setHover(mins.reduce((b, c) => (Math.abs(c - m) < Math.abs(b - m) ? c : b), mins[0] ?? 0));
  };
  return (
    <figure className="fva" style={{ margin: 0 }}>
      <div className="fva-legend" aria-hidden="true">
        <span><i className="key key-forecast" />Forecast median (p10–p90 range)</span>
        <span><i className="key key-actual" />Actual</span>
      </div>
      <div style={{ position: "relative" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-labelledby={tid} data-testid="fva-chart">
          <title id={tid}>{`${title}: forecast vs actual relative return (pp) by minutes after t0; values in the table view`}</title>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "axis-zero" : "grid"} />
              <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="tick">{v.toFixed(2)}</text>
            </g>
          ))}
          {[0, minutes / 2, minutes].map((m) => (
            <text key={m} x={x(m)} y={H - 8} textAnchor={m === minutes ? "end" : m === 0 ? "start" : "middle"} className="tick">{m} min</text>
          ))}
          {bandPath && <path d={bandPath} className="band" />}
          {p50 && <path d={p50} className="s-forecast" />}
          {act && <path d={act} className="s-actual" data-testid="fva-actual-line" />}
          {actual.length > 0 && <circle cx={x(actual.at(-1)!.min)} cy={y(actual.at(-1)!.relative_pp)} r={4} className="dot-actual" />}
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} className="crosshair" />}
          <rect
            x={PAD.l}
            y={PAD.t}
            width={W - PAD.l - PAD.r}
            height={H - PAD.t - PAD.b}
            fill="transparent"
            tabIndex={0}
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
            onFocus={() => setHover(mins[mins.length - 1] ?? null)}
            onBlur={() => setHover(null)}
            onKeyDown={(e) => {
              if (hover == null) return;
              const i = mins.indexOf(hover);
              if (e.key === "ArrowLeft" && i > 0) setHover(mins[i - 1]);
              if (e.key === "ArrowRight" && i < mins.length - 1) setHover(mins[i + 1]);
            }}
          />
        </svg>
        {at && hover != null && (
          <div className="fva-tip" style={{ left: `${(x(hover) / W) * 100}%` }} role="status">
            <div className="muted">t0 + {hover} min</div>
            <div><b>{fmt(at.f?.p50)}</b> <span className="muted">forecast median ({fmt(at.f?.p10)} ~ {fmt(at.f?.p90)})</span></div>
            <div><b>{fmt(at.a?.relative_pp)}</b> <span className="muted">actual</span></div>
          </div>
        )}
      </div>
      <details data-testid="fva-table">
        <summary>Table view</summary>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Minutes after t0</th>
                <th>Forecast p10</th>
                <th>Forecast p50</th>
                <th>Forecast p90</th>
                <th>Actual</th>
              </tr>
            </thead>
            <tbody>
              {mins.map((m) => {
                const f = forecast.find((p) => p.min === m);
                const a = actual.find((p) => p.min === m);
                return (
                  <tr key={m}>
                    <td>{m}</td>
                    <td>{fmt(f?.p10)}</td>
                    <td>{fmt(f?.p50)}</td>
                    <td>{fmt(f?.p90)}</td>
                    <td>{fmt(a?.relative_pp)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
