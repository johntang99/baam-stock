import Link from "next/link";
import { notFound } from "next/navigation";

import { fmt, loadReport } from "@/lib/replay";

import { redirect } from "next/navigation";

import { getViewer } from "@/lib/data";

export const dynamic = "force-dynamic";

const LOCKED = [
  "target_definition_version",
  "quote_rule_version",
  "benchmark_version_id",
  "calendar_version",
  "model_version_id",
  "calibration_version",
  "schema_version",
  "sigma_model_version",
  "sigma_hat_pp",
  "threshold_k",
  "threshold_pp",
  "feature_set_version",
] as const;

export default async function ReplayPrediction({ params }: { params: Promise<{ prediction_id: string }> }) {
  if (!(await getViewer())) redirect("/login");
  const { prediction_id } = await params;
  const r = await loadReport(prediction_id);
  if (!r) notFound();
  const p = r.prediction;
  const s = r.settlement;
  const locked = (p.locked ?? {}) as Record<string, unknown>;
  const fails = r.checks.filter((c) => c.result === "FAIL").length;
  return (
    <main>
      <p>
        <Link href="/replay">← Replay reports</Link>
      </p>
      <h1>
        {p.prediction_id} · {p.target_row_id}
      </h1>
      {r.synthetic && (
        <p>
          <strong>Synthetic data (fictional)</strong>; does not reflect real market prices.
        </p>
      )}
      <p>
        {p.security_id} · Status <strong>{p.status}</strong>
        {p.abstain_reason ? ` (${p.abstain_reason})` : ""} · Sampling {p.sampling_rule}
        {p.schedule_slot_id ? ` / ${p.schedule_slot_id}` : ""} · Published {fmt(p.published_at)} · Checks{" "}
        {fails === 0 ? "all passed" : `${fails} failed`}
      </p>

      <h2>Prediction</h2>
      {p.probabilities ? (
        <p>
          {Object.entries(p.probabilities as Record<string, number>)
            .map(([k, v]) => `${k} ${v.toFixed(3)}`)
            .join(" · ")}{" "}
          → <strong>{p.predicted_class}</strong>; threshold ±{fmt(p.threshold_pp)}pp (σ̂ {fmt(p.sigma_hat_pp)})
        </p>
      ) : p.move_quantiles ? (
        <p>
          Expected move{" "}
          {Object.entries(p.move_quantiles as Record<string, unknown>)
            .filter(([k]) => k !== "unit")
            .map(([k, v]) => `${k} ${fmt(v)}`)
            .join(" · ")}{" "}
          pp
        </p>
      ) : (
        <p>Abstained; no probabilities.</p>
      )}

      <h2>Snapshot</h2>
      <p>
        {fmt(r.snapshot.snapshot_id)} · as_of {fmt(r.snapshot.analysis_as_of)} · {fmt(r.snapshot.market_state)} · Quality{" "}
        {fmt(r.snapshot.data_quality)} · Day {fmt(r.snapshot.day_return_pct)}% · Relative {fmt(r.snapshot.day_relative_pp)}pp
      </p>
      <p>{fmt(r.snapshot.explanation_summary)}</p>

      <h2>Locked inputs</h2>
      <table>
        <tbody>
          {LOCKED.map((k) => (
            <tr key={k}>
              <td>
                <code>{k}</code>
              </td>
              <td>{fmt(locked[k])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Model {fmt(r.model.model_version_id)} ({fmt(r.model.model_family)}, {fmt(r.model.status)})
      </p>

      <h2>Start / settlement quotes</h2>
      <table>
        <thead>
          <tr>
            <th />
            <th>quote_id</th>
            <th>quote_ts</th>
            <th>mid</th>
          </tr>
        </thead>
        <tbody>
          {(
            [
              ["t0", r.t0_quote],
              ["end", r.end_quote],
            ] as const
          ).map(([name, q]) => (
            <tr key={name}>
              <td>{name}</td>
              <td>{fmt(q?.quote_id)}</td>
              <td>{fmt(q?.quote_ts)}</td>
              <td>{fmt(q?.mid)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Settlement</h2>
      {s ? (
        <>
          <p>
            Stock {fmt(s.stock_return_pct)}% · Basket {fmt(s.benchmark_return_pct)}% · Relative {fmt(s.relative_return_pp)}pp · Class{" "}
            {fmt(s.outcome_class)} · Hit {fmt(s.hit)} · Brier {fmt(s.brier)}
            {s.abs_relative_move_pp !== null && s.abs_relative_move_pp !== undefined
              ? ` · |move| ${fmt(s.abs_relative_move_pp)} · pinball ${fmt(s.pinball_loss)}`
              : ""}
          </p>
          <p>
            Reason: {s.reason_text} (v{fmt(s.settlement_version)}, {r.settlement_versions} versions in total)
          </p>
        </>
      ) : (
        <p>{p.status === "abstained" ? "Abstained; not settled." : "Not settled yet."}</p>
      )}

      <h2>Checks</h2>
      <table>
        <tbody>
          {r.checks.map((c) => (
            <tr key={c.check}>
              <td>{c.check}</td>
              <td>{c.result}</td>
              <td>{c.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        <small>For research and validation only; not investment advice.</small>
      </p>
    </main>
  );
}
