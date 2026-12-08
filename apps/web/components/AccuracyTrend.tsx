// Running score of the main model by settlement day, one line per horizon (OQ-109). Server-rendered SVG: a grey dashed
// reference line for guessing, a thin dashed line in each horizon's colour for its class-frequency baseline on the same
// forecasts, direct end labels, and each point's value in a <title> plus the tables below it.
import type { TrendPoint } from "@/lib/accuracy";

const COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)"];

export function AccuracyTrend({
  series,
  metric,
  reference,
  label,
}: {
  series: { horizon: string; points: TrendPoint[] }[];
  metric: "hitRate" | "brier";
  reference: number;
  label: string;
}) {
  const days = [...new Set(series.flatMap((s) => s.points.map((p) => p.day)))].sort();
  if (!days.length) return <p className="muted small">Nothing settled yet.</p>;
  const W = 520;
  const H = 200;
  const m = { t: 10, r: 46, b: 24, l: 40 };
  const baseKey = metric === "hitRate" ? "baseHitRate" : "baseBrier";
  const vals = series
    .flatMap((s) => s.points.flatMap((p) => [p[metric], p[baseKey] ?? p[metric]]))
    .concat(reference);
  const hi = metric === "hitRate" ? 1 : Math.max(1, Math.ceil(Math.max(...vals) * 4) / 4);
  const x = (d: string) => (days.length === 1 ? (m.l + W - m.r) / 2 : m.l + (days.indexOf(d) / (days.length - 1)) * (W - m.l - m.r));
  const y = (v: number) => H - m.b - (v / hi) * (H - m.t - m.b);
  const ticks = metric === "hitRate" ? [0, 0.25, 0.5, 0.75, 1] : [0, hi / 2, hi];
  const fmt = (v: number) => (metric === "hitRate" ? `${Math.round(v * 100)}%` : v.toFixed(2));
  const step = Math.max(1, Math.ceil(days.length / 6));
  const short = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={label} data-testid={`trend-${metric}`} style={{ maxHeight: 240 }}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} stroke="var(--line)" />
          <text x={m.l - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill="var(--muted)">
            {fmt(t)}
          </text>
        </g>
      ))}
      {days.map((d, i) =>
        i % step === 0 || i === days.length - 1 ? (
          <text key={d} x={x(d)} y={H - 6} textAnchor="middle" fontSize={11} fill="var(--muted)">
            {short(d)}
          </text>
        ) : null,
      )}
      <line x1={m.l} x2={W - m.r} y1={y(reference)} y2={y(reference)} stroke="var(--muted)" strokeDasharray="4 4" />
      <text x={m.l + 4} y={y(reference) - 5} fontSize={11} fill="var(--muted)">
        guess
      </text>
      {series.map((s, i) => {
        const pts = s.points;
        const d = pts.map((p, j) => `${j ? "L" : "M"}${x(p.day).toFixed(1)},${y(p[metric]).toFixed(1)}`).join("");
        const last = pts[pts.length - 1];
        const hasBase = pts.every((p) => p[baseKey] !== null);
        const bd = hasBase ? pts.map((p, j) => `${j ? "L" : "M"}${x(p.day).toFixed(1)},${y(p[baseKey]!).toFixed(1)}`).join("") : "";
        return (
          <g key={s.horizon}>
            {hasBase ? (
              <g data-testid={`trend-${metric}-base-${s.horizon}`}>
                <path d={bd} fill="none" stroke={COLORS[i % COLORS.length]} strokeWidth={1.5} strokeDasharray="2 3" opacity={0.8} />
                {pts.map((p) => (
                  <circle key={p.day} cx={x(p.day)} cy={y(p[baseKey]!)} r={6} fill="transparent">
                    <title>{`${s.horizon} baseline · ${short(p.day)} · ${p.n} settled · ${fmt(p[baseKey]!)}`}</title>
                  </circle>
                ))}
              </g>
            ) : null}
            <path d={d} fill="none" stroke={COLORS[i % COLORS.length]} strokeWidth={2} />
            {pts.map((p) => (
              <circle key={p.day} cx={x(p.day)} cy={y(p[metric])} r={4} fill={COLORS[i % COLORS.length]} stroke="var(--card)" strokeWidth={2}>
                <title>{`${s.horizon} · ${short(p.day)} · ${p.n} settled · ${fmt(p[metric])}`}</title>
              </circle>
            ))}
            <text x={x(last.day) + 8} y={y(last[metric]) + 4} fontSize={11} fill="var(--fg)">
              {s.horizon}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
