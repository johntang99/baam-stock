"use client";
// Whole-session forecast vs actual (DP 2.25; D-44; prototype "预测与实际"): every relative-return window of the
// session on one 09:30–16:00 ET axis. Each window starts at its own t0: the locked forecast (dashed p50 with the
// p10–p90 band) and the actual path; a settled window ends in a dot (ringed when it landed outside p10–p90).
// Dotted verticals are the slots, a solid one the clock on a live session. Hover / focus reads the windows at a
// minute; the slot table under the chart carries the same numbers.
import { useId, useState } from "react";

import type { Window } from "@/lib/session-fva";

const W = 1000;
const H = 260;
const PAD = { l: 52, r: 14, t: 22, b: 28 };
const SESSION = 390;
const fmt = (v: number | undefined | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}pp`);
const clock = (m: number) => {
  const t = 9 * 60 + 30 + m;
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

export function SessionFvaChart({
  windows,
  marks,
  nowMin,
  title,
  labels,
}: {
  windows: Window[];
  marks: { slot_id: string; time_et: string; at: number }[];
  nowMin: number | null;
  title: string;
  labels: Record<string, string>; // prediction_id -> "10:00 60-min direction" (plain data: this is a client component)
}) {
  const [hover, setHover] = useState<number | null>(null);
  const tid = useId();
  const vals = [0, ...windows.flatMap((w) => [...w.forecast.flatMap((p) => [p.p10, p.p90]), ...w.actual.map((a) => a.relative_pp)])].filter(
    (v): v is number => typeof v === "number",
  );
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  const padv = Math.max(0.1, (hi - lo) * 0.1);
  lo -= padv;
  hi += padv;
  const x = (m: number) => PAD.l + (Math.min(Math.max(m, 0), SESSION) / SESSION) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
  const line = (pts: { m: number; v: number }[]) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.m).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  const ticks = [lo, 0, hi].map((v) => +v.toFixed(2)).filter((v, i, a) => a.indexOf(v) === i);
  const live = nowMin != null && nowMin >= 0 && nowMin <= SESSION;
  const covering = (m: number) =>
    windows
      .map((w) => {
        const k = m - w.start;
        const last = Math.max(w.forecast.at(-1)?.min ?? 0, w.actual.at(-1)?.min ?? 0);
        if (k < 0 || k > last) return null;
        const near = <T extends { min: number }>(ps: T[]) => ps.filter((p) => p.min <= k).at(-1);
        return { w, f: near(w.forecast), a: near(w.actual), k };
      })
      .filter((v): v is NonNullable<typeof v> => v != null);
  const at = hover == null ? [] : covering(hover);
  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    setHover(Math.round(((e.clientX - r.left) / r.width) * SESSION));
  };
  return (
    <figure className="fva fva-session" style={{ margin: 0 }} data-testid="session-chart">
      <div className="fva-legend" aria-hidden="true">
        <span>
          <i className="key key-forecast" />
          Forecast median (p10–p90 range)
        </span>
        <span>
          <i className="key key-actual" />
          Actual, from each window's start
        </span>
        <span>
          <i className="key-dot" />
          Settled
        </span>
        <span>
          <i className="key-dot out" />
          Settled outside p10–p90
        </span>
      </div>
      <div className="fva-scroll">
      <div style={{ position: "relative" }} className="fva-plot">
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-labelledby={tid}>
          <title id={tid}>{`${title}: each slot forecast's window on the session clock, relative return vs the basket (pp); values in the slot table`}</title>
          {ticks.map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={v === 0 ? "axis-zero" : "grid"} />
              <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="tick">
                {v.toFixed(2)}
              </text>
            </g>
          ))}
          {[0, 60, 120, 180, 240, 300, 390].map((m) => (
            <text key={m} x={x(m)} y={H - 8} textAnchor={m === SESSION ? "end" : m === 0 ? "start" : "middle"} className="tick">
              {clock(m)}
            </text>
          ))}
          {marks.map((s) => {
            const done = windows.some((w) => w.slot_id === s.slot_id) || !live || s.at <= (nowMin ?? 0);
            return (
              <g key={s.slot_id} data-testid={`slot-mark-${s.slot_id}`}>
                <line x1={x(s.at)} x2={x(s.at)} y1={PAD.t - 6} y2={H - PAD.b} className="slot-mark" strokeDasharray={done ? "1 3" : "4 4"} />
                <text x={x(s.at) + 3} y={PAD.t - 9} className="tick">
                  {s.time_et}
                  {done ? "" : " pending"}
                </text>
              </g>
            );
          })}
          {windows.map((w) => {
            const band = w.forecast.filter((p) => p.p10 != null && p.p90 != null);
            const bandPath =
              band.length > 1
                ? `${line(band.map((p) => ({ m: w.start + p.min, v: p.p90! })))}L${band
                    .slice()
                    .reverse()
                    .map((p) => `${x(w.start + p.min).toFixed(1)},${y(p.p10!).toFixed(1)}`)
                    .join("L")}Z`
                : "";
            const p50 = line(w.forecast.filter((p) => p.p50 != null).map((p) => ({ m: w.start + p.min, v: p.p50! })));
            const act = w.actual.length > 1 ? line(w.actual.map((a) => ({ m: w.start + a.min, v: a.relative_pp }))) : "";
            const end = w.actual.at(-1);
            return (
              <g key={w.prediction_id} data-testid={`window-${w.prediction_id}`}>
                {bandPath && <path d={bandPath} className="band" />}
                {p50 && <path d={p50} className="s-forecast" />}
                {act && <path d={act} className="s-actual" />}
                {w.settled_pp != null && end && (
                  <circle
                    cx={x(w.start + end.min)}
                    cy={y(end.relative_pp)}
                    r={4.5}
                    className={w.inside_p80 === false ? "dot-out" : "dot-actual"}
                    data-testid={`settled-dot-${w.prediction_id}`}
                  />
                )}
              </g>
            );
          })}
          {live && (
            <g data-testid="now-line">
              <line x1={x(nowMin!)} x2={x(nowMin!)} y1={PAD.t} y2={H - PAD.b} className="now-line" />
              <text x={x(nowMin!) - 4} y={H - PAD.b - 5} textAnchor="end" className="tick">
                Now {clock(nowMin!)}
              </text>
            </g>
          )}
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} className="crosshair" />}
          <rect
            x={PAD.l}
            y={PAD.t}
            width={W - PAD.l - PAD.r}
            height={H - PAD.t - PAD.b}
            fill="transparent"
            tabIndex={0}
            aria-label="Read the forecast windows at a time; arrow keys move by 5 minutes"
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
            onFocus={() => setHover(windows[0] ? windows[0].start + 60 : 0)}
            onBlur={() => setHover(null)}
            onKeyDown={(e) => {
              if (hover == null) return;
              if (e.key === "ArrowLeft") setHover(Math.max(0, hover - 5));
              if (e.key === "ArrowRight") setHover(Math.min(SESSION, hover + 5));
            }}
          />
        </svg>
        {hover != null && (
          <div
            className="fva-tip"
            // anchored on the side away from the edge so it never clips; sits below the slot labels
            style={x(hover) < W / 2 ? { left: `${(x(hover) / W) * 100}%`, transform: "none", top: "28px" } : { right: `${100 - (x(hover) / W) * 100}%`, left: "auto", transform: "none", top: "28px" }}
            role="status"
          >
            <div className="muted">{clock(hover)} ET</div>
            {at.length === 0 ? (
              <div className="muted">No forecast window at this time</div>
            ) : (
              at.map(({ w, f, a, k }) => (
                <div key={w.prediction_id}>
                  <span className="muted">{labels[w.prediction_id] ?? w.prediction_id} +{k} min:</span> forecast <b>{fmt(f?.p50)}</b> <span className="muted">({fmt(f?.p10)} ~ {fmt(f?.p90)})</span> · actual{" "}
                  <b>{fmt(a?.relative_pp)}</b>
                </div>
              ))
            )}
          </div>
        )}
      </div>
      </div>
    </figure>
  );
}
