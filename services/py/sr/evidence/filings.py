"""SEC filing calendar (OQ-86): form, 8-K item codes and acceptance time of every filing, from EDGAR submissions JSON.

Metadata only (no documents, no LLM): enough for point-in-time event TIMING features (sr.features.event_feats evf-0.2)
over the whole training history, and refreshed the same way for live use. Public SEC data; the parquet lives in the
git-ignored data directory.

category:
  earnings         8-K (or 8-K/A) with item 2.02 "Results of Operations and Financial Condition"
  periodic_report  10-Q / 10-K (and amendments)
  filing_other     any other 8-K / 6-K (6-K carries no item codes: foreign issuers' results are not told apart)
known_at = acceptance time + `known_lag_s` (EDGAR dissemination and the poll interval): the first moment a system
polling EDGAR could have known it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from sr.config import load, repo_root
from sr.evidence.sources.sec import parse_acceptance
from sr.evidence.sources.transport import Transport

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
PAGE_URL = "https://data.sec.gov/submissions/{name}"
COLS = ["security_id", "ticker", "accession", "form", "items", "accepted_at", "known_at", "category"]


def cfg() -> dict[str, Any]:
    return dict(load("evidence")["filing_calendar"])


def calendar_path() -> Path:
    p = Path(cfg()["path"])
    return p if p.is_absolute() else repo_root() / p


def category(form: str, items: str) -> str | None:
    f = form.upper()
    if f in ("8-K", "8-K/A"):
        return "earnings" if "2.02" in [x.strip() for x in items.split(",")] else "filing_other"
    if f in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
        return "periodic_report"
    if f in ("6-K", "6-K/A"):
        return "filing_other"
    return None  # Form 4, S-8, proxy … are not events here


def _rows(block: dict[str, Any], ticker: str, tz: str, lag: timedelta) -> Iterable[dict[str, Any]]:
    n = len(block.get("accessionNumber", []))
    items = block.get("items") or [""] * n
    for i in range(n):
        cat = category(str(block["form"][i]), str(items[i] or ""))
        acc = str(block.get("acceptanceDateTime", [""] * n)[i] or "")
        if cat is None or not acc:
            continue
        at = parse_acceptance(acc, tz)
        yield {
            "security_id": f"sec_{ticker.lower()}",
            "ticker": ticker,
            "accession": block["accessionNumber"][i],
            "form": block["form"][i],
            "items": str(items[i] or ""),
            "accepted_at": pd.Timestamp(at),
            "known_at": pd.Timestamp(at + lag),
            "category": cat,
        }


def fetch_calendar(transport: Transport, tickers: list[str], since: str | None = None) -> pd.DataFrame:
    """Every listed filing of each ticker (recent block + older pages), as COLS. Free; ~2-4 requests per ticker."""
    c = cfg()
    tz = load("evidence")["sec_edgar"]["acceptance_datetime_tz"]
    lag = timedelta(seconds=int(c["known_lag_s"]))
    sub_url = load("evidence")["sec_edgar"]["submissions_url"]
    names = json.loads(transport.get(TICKERS_URL))
    cik = {str(v["ticker"]).upper(): f"{int(v['cik_str']):010d}" for v in names.values()}
    missing = [t for t in tickers if t.upper() not in cik]
    if missing:
        raise KeyError(f"tickers not in SEC company_tickers.json: {missing}")
    out: list[dict[str, Any]] = []
    for t in tickers:
        sub = json.loads(transport.get(sub_url.format(cik=cik[t.upper()])))
        filings = sub.get("filings", {})
        out += _rows(filings.get("recent", {}), t, tz, lag)
        for page in filings.get("files", []):
            if since and str(page.get("filingTo", "9999")) < since:
                continue
            out += _rows(json.loads(transport.get(PAGE_URL.format(name=page["name"]))), t, tz, lag)
    f = pd.DataFrame(out, columns=COLS)
    if since:
        f = f[f["accepted_at"] >= pd.Timestamp(since, tz="UTC")]
    return f.drop_duplicates("accession").sort_values(["accepted_at", "ticker"]).reset_index(drop=True)


def default_tickers() -> list[str]:
    """Every peer basket's constituents (semis, megacap: OQ-92) plus the onboarded second batch (TSM, MRVL)."""
    bm = load("benchmarks")
    cons = [
        c
        for name in bm["peer_baskets"]
        for c in [*bm[name]["constituents"], *bm[name].get("extra_targets", [])]
    ]
    return list(dict.fromkeys([*cons, "TSM", "MRVL"]))


def sync_calendar(tickers: list[str] | None = None, transport: Transport | None = None) -> pd.DataFrame:
    """Re-read the calendar from EDGAR (free; SEC_EDGAR_USER_AGENT) and replace the parquet atomically."""
    from sr.evidence.sources.transport import LiveTransport

    sec = load("evidence")["sec_edgar"]
    tr = transport or LiveTransport(sec["user_agent_env"], min(5.0, float(sec["max_requests_per_s"])))
    f = fetch_calendar(tr, tickers or default_tickers(), cfg()["since"])
    p = calendar_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    f.to_parquet(tmp, index=False)
    tmp.replace(p)  # readers never see a half-written file
    return f


def event_times_from_calendar(cal: pd.DataFrame, security_ids: Iterable[str] | None = None) -> pd.DataFrame:
    """The (security_id, event_id, known_at, category) frame the event features read."""
    f = cal if security_ids is None else cal[cal["security_id"].isin(list(security_ids))]
    f = f.reset_index(drop=True)
    return pd.DataFrame(
        {
            "security_id": f["security_id"],
            "event_id": "filing:" + f["accession"].astype(str),
            "known_at": pd.to_datetime(f["known_at"], utc=True),
            "category": f["category"],
        }
    )
