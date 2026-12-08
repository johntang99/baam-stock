import { AccuracyTrend } from "@/components/AccuracyTrend";
import { AdminNav } from "@/components/AdminNav";
import { attempt, Empty, Failed } from "@/components/States";
import { denied } from "@/lib/admin-page";
import {
  asOf,
  byModel,
  byStock,
  CHANCE_HIT,
  confidence,
  etDay,
  horizonOf,
  insideRange,
  modelName,
  recent,
  score,
  tickerOf,
  trend,
  UNIFORM_BRIER,
  upcoming,
} from "@/lib/accuracy";
import { CLASS_LABEL, etDateTime, label, pct as signedPct, pp } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

const share = (v: number | null) => (v === null ? "—" : `${Math.round(v * 100)}%`);
const dec = (v: number | null) => (v === null ? "—" : v.toFixed(3));
const day = (d: string) => (d ? new Date(`${d}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" }) : "—");

// Research admin · forecast accuracy (OQ-109): every published daily forecast (main model and shadows) against what
// happened, read live from the database on each visit. The rows are internal_shadow (researcher+, DC 0.7.8); this page
// is a research view, not a trade signal, and changes nothing.
export default async function Accuracy({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/accuracy");
  if (no) return no;
  const r = await attempt(() => db.accuracyRows());
  if (!r.ok) return <Failed error={r.error} retry="/admin/accuracy" />;
  const now = Date.now();
  const rows = asOf(r.data, now);
  const main = score(rows.filter((x) => x.is_primary));
  const all = score(rows);
  const ranges = score(rows.filter((x) => !x.is_primary && x.interval_method === "mv-0.1"));
  const series = trend(rows);
  const lastSettle = rows.filter((x) => x.settled_at).map((x) => x.settled_at!).sort().at(-1) ?? null;

  return (
    <main>
      <h1>Forecast accuracy</h1>
      <AdminNav current="/admin/accuracy" />
      {rows.length === 0 ? (
        <Empty>No daily forecasts published yet.</Empty>
      ) : (
        <>
          <p data-testid="accuracy-takeaway" style={{ fontSize: "1.05rem", maxWidth: "70ch" }}>
            {main.settled === 0 ? (
              <>No main-model forecast has settled yet; {all.pending} are waiting for their closing prices.</>
            ) : (
              <>
                The main model got <strong>{main.hits}</strong> of <strong>{main.settled}</strong> settled forecasts right (<strong>{share(main.hitRate)}</strong>
                ), against about {share(CHANCE_HIT)} by guessing, with a Brier score of <strong>{dec(main.brier)}</strong> (a one-third guess scores{" "}
                {UNIFORM_BRIER.toFixed(3)}; lower is better). {main.settled < 30 ? "Too few results to judge yet: a verdict needs about 30 settled forecasts per horizon." : null}
              </>
            )}
          </p>
          <p className="muted small">
            Daily 16:30 ET research forecasts: will each stock beat, match or trail its peer basket over 1, 5 or 20 trading days. Research shadow only, not a
            trade signal. Read live from the database; latest settlement {etDateTime(lastSettle)}.
          </p>

          <section className="cards g4" data-testid="accuracy-kpis">
            <div className="card" data-testid="kpi-hit">
              <h3 className="muted small">Main model · calls right</h3>
              <div className="num" style={{ fontSize: "1.8rem" }}>{share(main.hitRate)}</div>
              <div className="muted small">Guessing ≈ {share(CHANCE_HIT)} · {main.settled} settled</div>
            </div>
            <div className="card" data-testid="kpi-brier">
              <h3 className="muted small">Main model · Brier score</h3>
              <div className="num" style={{ fontSize: "1.8rem" }}>{dec(main.brier)}</div>
              <div className="muted small">One-third guess = {UNIFORM_BRIER.toFixed(3)} · lower is better</div>
            </div>
            <div className="card" data-testid="kpi-count">
              <h3 className="muted small">Settled · waiting</h3>
              <div className="num" style={{ fontSize: "1.8rem" }}>
                {all.settled} · {all.pending}
              </div>
              <div className="muted small">Main and shadow models, all horizons</div>
            </div>
            <div className="card" data-testid="kpi-range">
              <h3 className="muted small">Move ranges that held the outcome</h3>
              <div className="num" style={{ fontSize: "1.8rem" }}>{share(ranges.coverage)}</div>
              <div className="muted small">Target 80% · {ranges.ranged} settled</div>
            </div>
          </section>

          <section className="cards g2" style={{ marginTop: "0.8rem" }}>
            <div className="card">
              <h2>Share of calls right, running total</h2>
              <p className="muted small">Main model, by settlement day. Dashed line: guessing.</p>
              <AccuracyTrend series={series} metric="hitRate" reference={CHANCE_HIT} label="Main model running share of calls right by horizon" />
            </div>
            <div className="card">
              <h2>Brier score, running average</h2>
              <p className="muted small">Main model, by settlement day. Dashed line: one-third guess. Lower is better.</p>
              <AccuracyTrend series={series} metric="brier" reference={UNIFORM_BRIER} label="Main model running Brier score by horizon" />
            </div>
          </section>

          <h2>Each model</h2>
          <p className="muted small">The main model is the one the system publishes; shadow models run beside it on the same days for comparison.</p>
          <div className="table-wrap">
            <table data-testid="accuracy-models" style={{ whiteSpace: "nowrap" }}>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Horizon</th>
                  <th>Settled</th>
                  <th>Right</th>
                  <th>Brier</th>
                  <th>In range</th>
                  <th>Waiting</th>
                </tr>
              </thead>
              <tbody>
                {byModel(rows).map((m) => (
                  <tr key={m.model_version_id} data-testid={`acc-model-${m.model_version_id}`}>
                    <td title={m.model_version_id}>{m.name}</td>
                    <td>{m.horizon}</td>
                    <td className="tnum">{m.settled}</td>
                    <td className="tnum">{share(m.hitRate)}</td>
                    <td className="tnum">{dec(m.brier)}</td>
                    <td className="tnum">{m.ranged ? `${share(m.coverage)} of ${m.ranged}` : "—"}</td>
                    <td className="tnum">{m.pending}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2>Main model by stock</h2>
          <p className="muted small">All horizons. Average vs basket is the stock&apos;s move minus its peer basket&apos;s, over settled windows.</p>
          <div className="table-wrap">
            <table data-testid="accuracy-stocks" style={{ whiteSpace: "nowrap" }}>
              <thead>
                <tr>
                  <th>Stock</th>
                  <th>Settled</th>
                  <th>Right</th>
                  <th>Share right</th>
                  <th>Brier</th>
                  <th>Avg vs basket</th>
                  <th>Waiting</th>
                </tr>
              </thead>
              <tbody>
                {byStock(rows).map((s) => (
                  <tr key={s.ticker} data-testid={`acc-stock-${s.ticker}`}>
                    <td>{s.ticker}</td>
                    <td className="tnum">{s.settled}</td>
                    <td className="tnum">{s.hits}</td>
                    <td className="tnum">{share(s.hitRate)}</td>
                    <td className="tnum">{dec(s.brier)}</td>
                    <td className="tnum">{pp(s.meanRel)}</td>
                    <td className="tnum">{s.pending}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2>Settled forecasts, newest first</h2>
          <p className="muted small">Confidence is the probability the model gave its pick. Range is the move models&apos; 10th–90th percentile move vs basket.</p>
          {all.settled === 0 ? (
            <Empty>No forecast has settled yet.</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="accuracy-recent" style={{ whiteSpace: "nowrap" }}>
                <thead>
                  <tr>
                    <th>Settled</th>
                    <th>Stock</th>
                    <th>Horizon</th>
                    <th>Model</th>
                    <th>Predicted</th>
                    <th>Confidence</th>
                    <th>Stock</th>
                    <th>Basket</th>
                    <th>vs basket</th>
                    <th>Actual</th>
                    <th>Result</th>
                    <th>Range</th>
                  </tr>
                </thead>
                <tbody>
                  {recent(rows, 80).map((x) => {
                    const c = confidence(x);
                    const inside = insideRange(x);
                    return (
                      <tr key={x.prediction_id} data-testid={`acc-row-${x.prediction_id}`}>
                        <td>{day(etDay(x.target_end_at))}</td>
                        <td>{tickerOf(x.security_id)}</td>
                        <td>{horizonOf(x.target_row_id)}</td>
                        <td title={x.model_version_id ?? ""}>{modelName(x)}</td>
                        <td>{label(CLASS_LABEL, x.predicted_class)}</td>
                        <td className="tnum">{c === null ? "—" : share(c)}</td>
                        <td className="tnum">{signedPct(x.stock_pct)}</td>
                        <td className="tnum">{signedPct(x.basket_pct)}</td>
                        <td className="tnum">{pp(x.rel_pp)}</td>
                        <td>{label(CLASS_LABEL, x.actual)}</td>
                        <td>{x.hit ? <span className="badge ok">Right</span> : <span className="badge bad">Wrong</span>}</td>
                        <td className="tnum">
                          {x.range_lo === null || x.range_hi === null ? "—" : `${pp(x.range_lo, 1)} to ${pp(x.range_hi, 1)}`}
                          {inside === null ? null : inside ? <span className="muted"> · inside</span> : <span className="down"> · outside</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          <h2>Coming up</h2>
          <p className="muted small">Forecasts waiting for their closing price, by the day they settle (New York).</p>
          {upcoming(rows).length === 0 ? (
            <Empty>Nothing waiting.</Empty>
          ) : (
            <div className="table-wrap">
              <table data-testid="accuracy-upcoming">
                <thead>
                  <tr>
                    <th>Settles</th>
                    <th>Horizon</th>
                    <th>Main</th>
                    <th>Shadow</th>
                  </tr>
                </thead>
                <tbody>
                  {upcoming(rows).map((u) => (
                    <tr key={`${u.day}-${u.horizon}`} data-testid={`acc-up-${u.day}-${u.horizon}`}>
                      <td>{day(u.day)}</td>
                      <td>{u.horizon}</td>
                      <td className="tnum">{u.main}</td>
                      <td className="tnum">{u.shadow}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <details style={{ marginTop: "1rem" }}>
            <summary>How to read these numbers</summary>
            <p className="small">
              <strong>Right</strong>: the forecast&apos;s most likely outcome (outperform, flat or underperform its peer basket) is what happened. Flat means within ±0.25 ×
              the stock&apos;s expected move. With three outcomes, guessing gets about one in three.
            </p>
            <p className="small">
              <strong>Brier score</strong>: how far the three probabilities were from what happened, from 0 (perfect) to 2. Saying one third each every time scores{" "}
              {UNIFORM_BRIER.toFixed(3)}. It rewards confidence when right and caution when unsure, so it is the better measure of improvement.
            </p>
            <p className="small">
              <strong>Windows</strong>: a forecast published after a day&apos;s close runs from the next close to the close 1, 5 or 20 trading days later, so it could
              still be acted on.
            </p>
            <p className="small">
              <strong>Move range</strong>: the move models give a range the stock&apos;s move vs its basket should land in 8 times out of 10; coverage near 80% means the
              ranges are honest.
            </p>
          </details>
        </>
      )}
    </main>
  );
}
