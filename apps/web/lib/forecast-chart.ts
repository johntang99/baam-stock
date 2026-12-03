// Daily relative-performance chart data of one forecast (forecast detail and replay pages): the locked peer basket,
// ~130 days of daily bars around publication, then forecastChart() (same arithmetic as the mid-horizon settlement).
import type { DataSource } from "./data/types.ts";
import { forecastChart, type ForecastChartModel } from "./relative.ts";

export async function forecastChartData(
  db: DataSource,
  p: { security_id: string; published_at?: string | null; target_row_id: string; locked?: unknown },
): Promise<{ model: ForecastChartModel | null; reason: string | null }> {
  const bm = (p.locked as { benchmark_version_id?: string } | null)?.benchmark_version_id;
  if (!bm || !p.published_at) return { model: null, reason: "This forecast has no locked peer basket." };
  const bench = await db.benchmark(bm);
  if (!bench) return { model: null, reason: `Peer basket ${bm} not found.` };
  const weights = Object.fromEntries(bench.constituents.map((c) => [c.security_id, c.weight]));
  const from = new Date(Date.parse(p.published_at) - 130 * 86_400_000).toISOString().slice(0, 10);
  const bars = await db.dailyBars([p.security_id, ...Object.keys(weights)], from);
  const model = forecastChart(p, bars, weights, Date.now());
  return { model, reason: model ? null : "No daily closes for this stock and its peer basket around the publication date." };
}
