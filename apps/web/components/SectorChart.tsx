"use client";

import { useId, useState } from "react";

import type { SectorPoint } from "@/lib/relative";

const W = 720;
const H = 260;
const PAD = { l: 48, r: 96, t: 14, b: 30 };

const fmt = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);

function niceTicks(lo: number, hi: number, n = 5): number[] {
  const span = hi - lo || 1;
  const raw = span / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 1e6) / 1e6);
  return out;
}

type Key = "stock_pct" | "basket_pct" | "ref_pct";

/**
 * Stock vs peer basket vs reference ETF, total-return % from the first session shown (daily closes). Three series in
 * the fixed categorical order, legend plus end labels (pushed apart when close), hover crosshair, table view.
 */
export function SectorChart({ points, ticker, refName }: { points: SectorPoint[]; ticker: string; refName: string | null }) {
  const tid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const series: { key: Key; name: string; color: string; dash?: boolean }[] = [
    { key: "stock_pct", name: ticker, color: "var(--series-1)" },
    { key: "basket_pct", name: `Peer basket ex-${ticker}`, color: "var(--series-2)" },
    ...(refName && points.some((p) => p.ref_pct != null) ? [{ key: "ref_pct" as Key, name: `${refName} (reference)`, color: "var(--series-3)", dash: true }] : []),
  ];
  const ys = points.flatMap((p) => series.map((s) => p[s.key])).filter((v): v is number => v != null);
  ys.push(0);
  const pad = (Math.max(...ys) - Math.min(...ys)) * 0.08 || 1;
  const lo = Math.min(...ys) - pad;
  const hi = Math.max(...ys) + pad;
  const xMax = Math.max(points.length - 1, 1);
  const x = (i: number) => PAD.l + (i / xMax) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
  const path = (k: Key) => {
    let d = "";
    let pen = false;
    points.forEach((p, i) => {
      const v = p[k];
      if (v == null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  // end labels: sorted by height, pushed at least 14 px apart
  const last = points.length - 1;
  const ends = series
    .map((s) => ({ s, v: points[last]?.[s.key] ?? null }))
    .filter((e): e is { s: (typeof series)[number]; v: number } => e.v != null)
    .map((e) => ({ ...e, ly: y(e.v) }))
    .sort((a, b) => a.ly - b.ly);
  for (let i = 1; i < ends.length; i++) if (ends[i].ly - ends[i - 1].ly < 14) ends[i].ly = ends[i - 1].ly + 14;
  const xLabels = [0, Math.round(last / 3), Math.round((last * 2) / 3), last].filter((v, i, a) => v >= 0 && a.indexOf(v) === i);
  const h = hover != null ? points[hover] : null;
  const desc = `${ticker}, its peer basket${series.length > 2 ? ` and ${refName}` : ""}: total return from ${points[0]?.session_date} to ${points[last]?.session_date}; values in the table view`;
  return (
    <figure className="rel" style={{ margin: 0 }}>
      <div className="chart-legend" aria-hidden="true">
        {series.map((s) => (
          <span key={s.key}>
            <i className="key" style={{ borderTop: `2px ${s.dash ? "dashed" : "solid"} ${s.color}` }} />
            {s.name}
          </span>
        ))}
      </div>
      <div style={{ position: "relative" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-labelledby={tid} data-testid="sector-chart">
          <title id={tid}>{desc}</title>
          {niceTicks(lo, hi).map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "axis-zero" : "gridline"} />
              <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="tick">
                {v > 0 ? `+${v}` : v}%
              </text>
            </g>
          ))}
          {series.map((s) => (
            <path key={s.key} d={path(s.key)} className="s-rel" style={{ stroke: s.color, strokeDasharray: s.dash ? "5 4" : undefined }} data-testid={`sector-${s.key}`} />
          ))}
          {ends.map((e) => (
            <g key={e.s.key}>
              <circle cx={x(last)} cy={y(e.v)} r={3.5} className="dot" style={{ fill: e.s.color }} />
              <text x={W - PAD.r + 8} y={e.ly + 4} className="lbl" style={{ fill: "var(--fg)" }}>
                {fmt(e.v)}
              </text>
            </g>
          ))}
          {xLabels.map((i) => (
            <text key={i} x={x(i)} y={H - 10} textAnchor="middle" className="tick">
              {points[i].session_date.slice(5)}
            </text>
          ))}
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
              setHover(i >= 0 && i <= last ? i : null);
            }}
            onMouseLeave={() => setHover(null)}
            onFocus={() => setHover(last)}
            onBlur={() => setHover(null)}
            onKeyDown={(e) => {
              if (hover == null) return;
              if (e.key === "ArrowLeft" && hover > 0) setHover(hover - 1);
              if (e.key === "ArrowRight" && hover < last) setHover(hover + 1);
            }}
          />
        </svg>
        {h && hover != null && (
          <div className="chart-tip" style={{ left: `${(x(hover) / W) * 100}%` }} role="status">
            <div className="muted">{h.session_date} close</div>
            {series.map((s) => (
              <div key={s.key}>
                <i className="key" style={{ borderTop: `2px ${s.dash ? "dashed" : "solid"} ${s.color}` }} /> {s.name} <b>{fmt(h[s.key])}</b>
              </div>
            ))}
          </div>
        )}
      </div>
      <details data-testid="sector-table">
        <summary>Table view</summary>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Session</th>
                {series.map((s) => (
                  <th key={s.key}>{s.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.session_date}>
                  <td>{p.session_date}</td>
                  {series.map((s) => (
                    <td key={s.key}>{fmt(p[s.key])}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
