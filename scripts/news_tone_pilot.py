"""News tone as a direction input for the daily forecasts (PDCA cycle 1, idea 2; research only).

OQ-112 found that the *amount* of news (news_z, has_news) does not help. This pilot tests what the news *says*:
Claude rates each Alpaca headline (+ summary) for each tagged covered ticker on a -2..+2 scale ("how good is this
for the stock relative to its peers"), plus whether it carries genuinely new, material information.

Pre-registered (2026-12-15, before any result was seen):
  inputs  tone_1d = sum of tone over items tagged with the ticker in (previous session 16:30, D 16:30] ET,
          tone_mat = the same over items rated material only, has_tone = any rated item; all known at 16:30 D.
  test    second-stage logit on the hz-0.2 Platt log-odds [log p_out/p_flat, log p_under/p_flat] with vs without
          the tone inputs, fitted on the first half of the news-history sessions and scored on the second half,
          exactly as scripts/news_direction_pilot.py (5d / 20d: non-overlapping windows).
  success paired Brier difference < 0 with the session-block 95 % CI excluding 0, for close_1d (primary) or close_5d.
          The news history starts 2026-04-29 (~7 months), so a pass is a reason to keep collecting and run as a shadow,
          not a gate pass (the 2-year holdout rule cannot be met).
LLM output is a feature for research only, never a published probability (MP §7-1).

Steps (each re-runnable; caches under data/news/):
  fetch                          Alpaca free news with headline + summary -> alpaca_headlines.parquet (free)
  score --allow-spend --max-usd 5  Claude ratings -> news_tone.parquet (PAID: user approved $5 on 2026-12-15)
  eval DS_1D DS_5D [--out F]     read-only on the database named by DIRECT_URL (use the local realdata DB)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sr.config import load, repo_root
from sr.db import connect

NEWS = repo_root() / "data" / "news"
HEADLINES = NEWS / "alpaca_headlines.parquet"
TONE = NEWS / "news_tone.parquet"
START = datetime(2026, 4, 29, tzinfo=UTC)
END = datetime(2026, 12, 5, tzinfo=UTC)
TICKERS = ["NVDA", "AMD", "AVGO", "MU", "AAPL", "AMZN", "TSLA", "SPCX"]
PROMPT_VERSION = "tone-0.1"
MODEL = "claude-opus-5-5"
BATCH = 40
SYSTEM = (
    "You rate financial news headlines for an internal research study. For each item and each listed ticker, give "
    "tone: an integer -2..+2 for how good the news is for THAT company's stock relative to its large-cap tech peers "
    "over the next days (-2 clearly bad, 0 neutral/irrelevant/routine, +2 clearly good), and material: true only if "
    "the item carries genuinely new, company-specific information (earnings, guidance, deals, regulation, products, "
    "management, legal), false for recaps, price-move commentary, lists, opinion or old news. Judge only from the "
    "text given; do not guess at prices. Return one entry per (item id, ticker) pair asked for."
)
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ratings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "ticker": {"type": "string"},
                    "tone": {"type": "integer", "enum": [-2, -1, 0, 1, 2]},
                    "material": {"type": "boolean"},
                },
                "required": ["id", "ticker", "tone", "material"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["ratings"],
    "additionalProperties": False,
}


def fetch() -> pd.DataFrame:
    from sr.evidence.sources.alpaca_news import AlpacaNewsSource

    src = AlpacaNewsSource(symbols=TICKERS)
    src.max_pages = 400
    rows, t = [], START
    while t < END:
        u = min(t + timedelta(days=7), END)
        for n in src.items(TICKERS, t, u):
            rows.append({"id": str(n.get("id")), "created_at": n.get("created_at"),
                         "symbols": ",".join(str(s).upper() for s in n.get("symbols") or []),
                         "headline": str(n.get("headline") or ""), "summary": str(n.get("summary") or "")})  # fmt: skip
        t = u
    f = pd.DataFrame(rows).drop_duplicates("id")
    f["created_at"] = pd.to_datetime(f["created_at"], utc=True)
    NEWS.mkdir(parents=True, exist_ok=True)
    f.to_parquet(HEADLINES)
    print(f"{len(f)} items {f['created_at'].min()} .. {f['created_at'].max()} -> {HEADLINES}")
    return f


def _pairs(items: pd.DataFrame) -> list[tuple[str, str, str]]:
    out = []
    for r in items.itertuples():
        tks = [t for t in str(r.symbols).split(",") if t in TICKERS]
        text = str(r.headline) + (f" — {str(r.summary)[:400]}" if r.summary else "")
        for tk in tks:
            out.append((str(r.id), tk, text))
    return out


def score(max_usd: float) -> None:
    import anthropic

    price = load("llm")["pricing_usd_per_mtok"][MODEL]
    items = pd.read_parquet(HEADLINES)
    done = pd.read_parquet(TONE) if TONE.exists() else pd.DataFrame(columns=["id", "ticker"])
    have = set(zip(done["id"].astype(str), done["ticker"].astype(str), strict=True))
    todo = [p for p in _pairs(items) if (p[0], p[1]) not in have]
    print(f"{len(todo)} (item, ticker) pairs to rate, cap ${max_usd:.2f}")
    client = anthropic.Anthropic()
    spent, out = 0.0, [done]
    for i in range(0, len(todo), BATCH):
        chunk = todo[i : i + BATCH]
        body = "\n".join(
            json.dumps({"id": a, "ticker": b, "text": c}, ensure_ascii=False) for a, b, c in chunk
        )
        resp = client.messages.create(
            model=MODEL,
            max_tokens=8000,
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": f"<items>\n{body}\n</items>"}],
        )
        u = resp.usage
        spent += (u.input_tokens * price["input"] + u.output_tokens * price["output"]) / 1e6
        if resp.stop_reason != "end_turn":
            print(f"batch {i // BATCH}: stop_reason {resp.stop_reason}, skipped")
        else:
            text = next(b.text for b in resp.content if b.type == "text")
            want = {(a, b) for a, b, _ in chunk}
            got = [r for r in json.loads(text)["ratings"] if (str(r["id"]), str(r["ticker"])) in want]
            if got:
                f = pd.DataFrame(got)
                f["prompt_version"], f["model"] = PROMPT_VERSION, getattr(resp, "model", MODEL)
                out.append(f)
                pd.concat(out, ignore_index=True).drop_duplicates(["id", "ticker"]).to_parquet(TONE)
        print(f"batch {i // BATCH + 1}/{(len(todo) + BATCH - 1) // BATCH}  spent ${spent:.3f}")
        if spent >= max_usd * 0.95:
            print("stopping: spend cap reached")
            break
        time.sleep(0.2)
    print(f"total spent ${spent:.3f}")


def _ndp() -> Any:
    p = Path(__file__).with_name("news_direction_pilot.py")
    spec = importlib.util.spec_from_file_location("ndp", p)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tone_features(
    items: pd.DataFrame, tone: pd.DataFrame, secs: list[str], sessions: list[Any]
) -> pd.DataFrame:
    from sr.horizon.features import publish_at

    t = tone.merge(items[["id", "created_at"]], on="id")
    pub = [pd.Timestamp(publish_at(d)) for d in sessions]
    out = []
    for sec in secs:
        tk = sec.removeprefix("sec_").upper()
        s = t[t["ticker"] == tk]
        for i, d in enumerate(sessions):
            lo = pub[i - 1] if i else pub[i] - pd.Timedelta(days=1)
            w = s[(s["created_at"] > lo) & (s["created_at"] <= pub[i])]
            out.append({"security_id": sec, "session_date": d, "f_tone_1d": float(w["tone"].sum()),
                        "f_tone_mat": float(w.loc[w["material"].astype(bool), "tone"].sum()),
                        "f_has_tone": float(len(w) > 0)})  # fmt: skip
    return pd.DataFrame(out)


def evaluate(conn: Any, ds: str, items: pd.DataFrame, tone: pd.DataFrame) -> dict[str, Any]:
    from sr.eval.metrics import CLASSES
    from sr.horizon.features import names
    from sr.horizon.labels import sessions_of
    from sr.train.calibrate import Calibrator
    from sr.train.train import design, fit_logit, load_dataset

    nd = _ndp()
    mc = load("horizon")["model"]
    row, frame = load_dataset(conn, ds)
    target = str(row["target_id"])
    k = sessions_of(target)
    kept = frame[frame["exclusion"].isna() & frame["split"].notna() & frame["label"].notna()]
    kept = kept[kept["sigma_hat_pp"].astype(float) > 0].reset_index(drop=True)
    base = names("hz-0.2")
    tr, cal = kept[kept["split"] == "train"], kept[kept["split"] == "calibration"]
    m = fit_logit(tr, base, float(mc["C"]), int(mc["max_iter"]), nd.SEED)
    m.calibrator = Calibrator.fit(m.raw_proba(design(cal, base)), nd._y(cal), 2**62)
    w = kept[kept["session_date"] >= START.date()].reset_index(drop=True)
    sess = sorted(w["session_date"].unique())
    w = w.merge(tone_features(items, tone, sorted(w["security_id"].unique()), sess),
                on=["security_id", "session_date"])  # fmt: skip
    p = np.clip(m.proba(design(w, base)), 1e-6, 1.0)
    w["f_base_lo"], w["f_base_lu"] = np.log(p[:, 0] / p[:, 1]), np.log(p[:, 2] / p[:, 1])
    days = [str(d) for d in w["session_date"]]
    y_pp = w["relative_pp"].astype(float).to_numpy()
    has = w["f_has_tone"].to_numpy() > 0
    desc = {
        "rows_with_tone_share": round(float(has.mean()), 3),
        "tone_vs_window_all": nd.spearman_ci(w["f_tone_1d"].to_numpy(), y_pp, days),
        "tone_vs_window_with_news": nd.spearman_ci(w.loc[has, "f_tone_1d"].to_numpy(), y_pp[has],
                                                   [d for d, h in zip(days, has, strict=True) if h]),
        "material_tone_vs_window": nd.spearman_ci(w["f_tone_mat"].to_numpy(), y_pp, days),
    }  # fmt: skip
    if k > 1:
        order = {d: i for i, d in enumerate(sess)}
        w = w[[order[d] % k == 0 for d in w["session_date"]]].reset_index(drop=True)
    u = sorted(w["session_date"].unique())
    mid = u[len(u) // 2]
    fit, te = w[w["session_date"] < mid], w[w["session_date"] >= mid].reset_index(drop=True)
    yt = nd._y(te)
    groups = [str(d) for d in te["session_date"]]
    base2 = ["base_lo", "base_lu"]
    sets = {"refit main": base2, "+ tone": base2 + ["tone_1d", "has_tone"],
            "+ material tone": base2 + ["tone_mat"], "+ both": base2 + ["tone_1d", "tone_mat", "has_tone"]}  # fmt: skip
    res: dict[str, Any] = {"dataset": ds, "target": target, "rows_fit": len(fit), "rows_test": len(te),
                           "fit": [str(u[0]), str(u[len(u) // 2 - 1])], "test": [str(mid), str(u[-1])],
                           "descriptive": desc, "brier": {}, "vs_refit_main": {}}  # fmt: skip
    briers = {}
    for name, feats in sets.items():
        s = fit_logit(fit, feats, float(mc["C"]), int(mc["max_iter"]), nd.SEED)
        b = nd.brier_rows(s.proba(design(te, feats)), yt)
        briers[name] = b
        res["brier"][name] = round(float(b.mean()), 5)
        if name != "refit main":
            res["vs_refit_main"][name] = nd.ci(b - briers["refit main"], groups)
    freq = np.asarray([float((fit["label"] == c).mean()) for c in CLASSES])
    res["brier"]["class_frequency (first half)"] = round(
        float(nd.brier_rows(np.tile(freq, (len(te), 1)), yt).mean()), 5
    )
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    s = sub.add_parser("score")
    s.add_argument("--allow-spend", action="store_true")
    s.add_argument("--max-usd", type=float, default=5.0)
    e = sub.add_parser("eval")
    e.add_argument("datasets", nargs="+")
    e.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch()
    elif a.cmd == "score":
        if not a.allow_spend:
            raise SystemExit("refusing: paid API calls; pass --allow-spend after the user's approval")
        score(a.max_usd)
    else:
        items, tone = pd.read_parquet(HEADLINES), pd.read_parquet(TONE)
        with connect() as conn:
            res = [evaluate(conn, d, items, tone) for d in a.datasets]
        text = json.dumps(res, indent=2, default=str)
        if a.out:
            a.out.parent.mkdir(parents=True, exist_ok=True)
            a.out.write_text(text + "\n")
        sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
