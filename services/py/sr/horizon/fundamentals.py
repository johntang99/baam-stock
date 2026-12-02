"""Point-in-time fundamentals and valuation (contract-1.0 fundamental_snapshots / valuation_snapshots; DP 5.03; AC-64;
OQ-75).

SEC XBRL companyfacts (public, free; https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json) gives every
reported fact with the filing DATE (`filed`) and accession. A fact is usable only from the end of its filing day
(`fundamentals.available_time_et`, conservative: the time of day is unknown), never from the fiscal period end.
Quarterly values are kept as `<metric>_q` (durations of 80-100 days), annual ones as `<metric>_fy`. A later filing
that reports a different value for the same period is a restatement: a new row naming the one it restates.
Live fetching goes through LiveTransport (SEC_EDGAR_USER_AGENT from the environment); tests use archived files.
Valuation has no source until D-16: NoValuation returns nothing and valuation never enters the features (hz-0.1).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime, time
from typing import Any

import pandas as pd

from sr.calendar.calendar import ET
from sr.config import load
from sr.db import Conn
from sr.evidence.sources.transport import Transport
from sr.ids import new_id
from sr.timeguard import assert_not_after, ensure_utc

SOURCE_ID = "src_sec_companyfacts"
URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


def cfg() -> dict[str, Any]:
    return dict(load("horizon")["fundamentals"])


def _at(d: date, hhmm: str) -> datetime:
    h, m = hhmm.split(":")
    return datetime.combine(d, time(int(h), int(m)), tzinfo=ET)


def parse_companyfacts(doc: dict[str, Any], security_id: str) -> list[dict[str, Any]]:
    c = cfg()
    gaap = (doc.get("facts") or {}).get("us-gaap") or {}
    forms = set(c["forms"])
    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for metric, tags in c["metrics"].items():
        for tag in tags:
            for unit, facts in ((gaap.get(tag) or {}).get("units") or {}).items():
                for f in facts:
                    if f.get("form") not in forms or not f.get("start") or not f.get("filed"):
                        continue
                    start, end = date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
                    days = (end - start).days
                    kind = "q" if 80 <= days <= 100 else "fy" if 350 <= days <= 380 else None
                    if kind is None:
                        continue
                    filed = date.fromisoformat(f["filed"])
                    if end > filed:
                        continue  # a fact cannot be filed before its period ends
                    name = f"{metric}_{kind}"
                    key = (name, f"{end.isoformat()}|{kind}", str(f.get("accn")))
                    if key in out:  # the first listed tag for a metric wins
                        continue
                    out[key] = {
                        "security_id": security_id,
                        "metric": name,
                        # the period itself (companyfacts fy / fp describe the FILING, not the reported period)
                        "fiscal_period": f"{kind}|{start.isoformat()}|{end.isoformat()}",
                        "period_end": end,
                        "value": float(f["val"]),
                        "unit": unit,
                        "form": f.get("form"),
                        "accession": f.get("accn"),
                        "source_id": SOURCE_ID,
                        "filed_at": _at(filed, "00:00"),
                        "available_at": _at(filed, str(c["available_time_et"])),
                    }
    return sorted(out.values(), key=lambda r: (r["metric"], r["period_end"], r["filed_at"]))


class CompanyFactsSource:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def fetch(self, cik: int, security_id: str) -> list[dict[str, Any]]:
        return parse_companyfacts(json.loads(self.transport.get(URL.format(cik=cik))), security_id)


def sync_fundamentals(
    conn: Conn, security_ids: Sequence[str], transport: Transport | None = None
) -> dict[str, dict[str, int]]:
    """SEC XBRL companyfacts -> fundamental_snapshots for each security (free, public; append-only)."""
    from sr.evidence.filings import TICKERS_URL
    from sr.evidence.sources.transport import LiveTransport

    sec = load("evidence")["sec_edgar"]
    tr = transport or LiveTransport(sec["user_agent_env"], min(5.0, float(sec["max_requests_per_s"])))
    cik = {
        f"sec_{str(v['ticker']).lower()}": int(v["cik_str"]) for v in json.loads(tr.get(TICKERS_URL)).values()
    }
    return {
        sid: ingest_fundamentals(conn, CompanyFactsSource(tr).fetch(cik[sid], sid)) for sid in security_ids
    }


def ingest_fundamentals(conn: Conn, rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Append-only; the same (security, metric, period, accession) is skipped; a different value for a period that
    already has one is a restatement of the newest earlier row."""
    out = {"inserted": 0, "restatements": 0, "unchanged": 0}
    for r in sorted(rows, key=lambda x: x["filed_at"]):
        prev = conn.execute(
            """select fundamental_id, value, accession from fundamental_snapshots
                where security_id = %s and metric = %s and fiscal_period = %s and filed_at <= %s
                order by filed_at desc, fundamental_id desc limit 1""",
            (r["security_id"], r["metric"], r["fiscal_period"], r["filed_at"]),
        ).fetchone()
        if prev is not None and (
            prev["accession"] == r["accession"] or abs(float(prev["value"]) - r["value"]) < 1e-9
        ):
            out["unchanged"] += 1
            continue
        restates = prev["fundamental_id"] if prev is not None else None
        conn.execute(
            """insert into fundamental_snapshots (fundamental_id, security_id, metric, fiscal_period, period_end, value,
                   unit, form, accession, source_id, filed_at, available_at, restates_fundamental_id)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (security_id, metric, fiscal_period, accession) do nothing""",
            (new_id("fun"), r["security_id"], r["metric"], r["fiscal_period"], r["period_end"], r["value"], r["unit"],
             r["form"], r["accession"], r["source_id"], r["filed_at"], r["available_at"], restates),
        )  # fmt: skip
        out["restatements" if restates else "inserted"] += 1
    return out


def load_pit(conn: Conn, security_ids: Sequence[str], as_of: datetime) -> pd.DataFrame:
    """Every fact available by as_of; per (security, metric, period) the newest available version."""
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = conn.execute(
        """select distinct on (security_id, metric, fiscal_period) security_id, metric, fiscal_period, period_end, value,
                  filed_at, available_at
             from fundamental_snapshots where security_id = any(%s) and available_at <= %s
            order by security_id, metric, fiscal_period, available_at desc, fundamental_id desc""",
        (list(security_ids), t),
    ).fetchall()
    f = pd.DataFrame([dict(r) for r in rows], columns=["security_id", "metric", "fiscal_period", "period_end", "value",
                                                       "filed_at", "available_at"])  # fmt: skip
    if len(f):
        assert_not_after(pd.to_datetime(f["available_at"], utc=True), as_of, "fundamentals")
        f["value"] = f["value"].astype(float)
    return f


def fundamental_features(facts: pd.DataFrame, security_id: str, as_of: datetime) -> dict[str, float]:
    """revenue_yoy, gross_margin_chg_yoy (latest quarter vs the quarter a year earlier), days_since_filing."""
    nan = float("nan")
    out = {"revenue_yoy": nan, "gross_margin_chg_yoy": nan, "days_since_filing": nan}
    f = facts[(facts["security_id"] == security_id)] if len(facts) else facts
    if f is None or f.empty:
        return out
    t = ensure_utc(as_of, "as_of")
    assert_not_after(pd.to_datetime(f["available_at"], utc=True), t, "fundamentals")
    rev = f[f["metric"] == "revenue_q"].sort_values("period_end")
    gp = f[f["metric"] == "gross_profit_q"].set_index("period_end")["value"]
    if len(rev):
        last = rev.iloc[-1]
        out["days_since_filing"] = float((t - pd.Timestamp(last["available_at"]).tz_convert("UTC")).days)
        prior = rev[(rev["period_end"] <= last["period_end"] - pd.Timedelta(days=350))
                    & (rev["period_end"] >= last["period_end"] - pd.Timedelta(days=380))]  # fmt: skip
        if len(prior) and float(prior.iloc[-1]["value"]) > 0:
            p = prior.iloc[-1]
            out["revenue_yoy"] = float(last["value"]) / float(p["value"]) - 1
            if last["period_end"] in gp.index and p["period_end"] in gp.index and float(last["value"]) > 0:
                out["gross_margin_chg_yoy"] = float(gp[last["period_end"]]) / float(last["value"]) - float(
                    gp[p["period_end"]]
                ) / float(p["value"])
    return out


class NoValuation:
    """Default until a licensed valuation source exists (D-16): nothing to ingest."""

    source_id = "none"

    def points(self, security_ids: Sequence[str], start: date, end: date) -> pd.DataFrame:
        return pd.DataFrame(
            columns=["security_id", "metric", "value", "as_of_date", "received_at", "available_at"]
        )


def ingest_valuation(conn: Conn, frame: pd.DataFrame, source_id: str) -> int:
    n = 0
    for r in frame.to_dict("records"):
        cur = conn.execute(
            """insert into valuation_snapshots (valuation_id, security_id, metric, value, as_of_date, source_id,
                   received_at, available_at) values (%s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (security_id, metric, as_of_date, source_id) do nothing returning valuation_id""",
            (new_id("val"), r["security_id"], r["metric"], float(r["value"]), r["as_of_date"], source_id,
             r["received_at"], r["available_at"]),
        ).fetchone()  # fmt: skip
        n += cur is not None
    return n
