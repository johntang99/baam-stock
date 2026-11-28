"""Stage 1 · identifiers (DP 2.09; MP §3 A row 1; OQ-64).

`resolve()` reads SEC's public ticker file (company_tickers_exchange.json) and the company's submissions JSON
through a Transport (live: identified User-Agent, rate-limited; tests and replay: an archive), and returns CIK,
legal name, exchange, SIC and fiscal year end. `apply()` links the ticker to an existing security, or creates the
company / security drafts (coverage tier `inactive` until the onboarding is approved) — no field is invented: what
the SEC files do not give stays null.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sr.config import load
from sr.db import Conn, jsonb
from sr.evidence.sources.transport import Transport


@dataclass(frozen=True)
class Resolved:
    status: str  # resolved | not_found | ambiguous | unsupported_exchange
    ticker: str
    cik: str | None = None
    legal_name: str | None = None
    exchange: str | None = None  # exchange_code (XNAS / XNYS / …)
    sec_exchange: str | None = None
    sic: str | None = None
    sic_description: str | None = None
    fiscal_year_end: str | None = None  # MMDD as SEC gives it
    security_type: str = "common"
    industry_template: str = "generic"
    notes: list[str] = field(default_factory=list)


def _template(sic: str | None) -> str:
    for prefix, tpl in load("onboarding")["resolve"]["template_by_sic"].items():
        if sic and str(sic).startswith(str(prefix)):
            return str(tpl)
    return "generic"


def resolve(ticker: str, transport: Transport) -> Resolved:
    cfg = load("onboarding")["resolve"]
    t = ticker.strip().upper()
    raw = json.loads(transport.get(cfg["tickers_url"]))
    fields = raw["fields"]
    rows = [dict(zip(fields, r, strict=True)) for r in raw["data"]]
    hits = [r for r in rows if str(r["ticker"]).upper() == t]
    if not hits:
        return Resolved("not_found", t, notes=["ticker not in SEC company_tickers_exchange.json"])
    ciks = {int(r["cik"]) for r in hits}
    if len(ciks) > 1:
        return Resolved("ambiguous", t, notes=[f"ticker maps to {len(ciks)} CIKs: {sorted(ciks)}"])
    h = hits[0]
    cik = f"{int(h['cik']):010d}"
    sec_ex = str(h.get("exchange") or "")
    ex = cfg["exchange_map"].get(sec_ex)
    sub: dict[str, Any] = {}
    notes = []
    try:
        sub = json.loads(transport.get(cfg["submissions_url"].format(cik=cik)))
    except Exception as e:  # noqa: BLE001 - the ticker file alone still identifies the company
        notes.append(f"submissions unavailable: {type(e).__name__}")
    forms = set(sub.get("filings", {}).get("recent", {}).get("form", []) or [])
    adr = bool(forms & set(cfg["foreign_forms"]))
    sic = str(sub.get("sic") or "") or None
    out = Resolved(
        "resolved" if ex else "unsupported_exchange",
        t,
        cik,
        str(sub.get("name") or h.get("name") or ""),
        ex,
        sec_ex,
        sic,
        sub.get("sicDescription"),
        sub.get("fiscalYearEnd"),
        "adr" if adr else "common",
        _template(sic),
        notes + ([] if ex else [f"exchange {sec_ex!r} not in exchange_map"]),
    )
    return out


def apply(conn: Conn, r: Resolved, today: date) -> tuple[str, str, bool]:
    """(company_id, security_id, created). Links to the existing security when the ticker is already known."""
    row = conn.execute(
        """select s.security_id, s.company_id from security_identifiers i join securities s using (security_id)
            where i.id_type = 'ticker' and i.value = %s and i.valid_to is null""",
        (r.ticker,),
    ).fetchone()
    if row is not None:
        conn.execute(
            "update companies set cik = coalesce(cik, %s), row_version = row_version + 1 where company_id = %s and cik is null",
            (r.cik, row["company_id"]),
        )
        return row["company_id"], row["security_id"], False
    key = r.ticker.lower().replace(".", "_").replace("-", "_")
    co, sec = f"co_{key}", f"sec_{key}"
    fy: dict[str, Any] = {"fy_end_mmdd": r.fiscal_year_end} if r.fiscal_year_end else {}
    conn.execute(
        """insert into companies (company_id, legal_name, cik, sector, industry, fiscal_calendar, row_version)
           values (%s, %s, %s, %s, %s, %s, 1) on conflict (company_id) do nothing""",
        (co, r.legal_name or r.ticker, r.cik, "unknown", r.sic_description or "unknown", jsonb(fy)),
    )
    conn.execute(
        """insert into securities (security_id, company_id, security_type, primary_exchange, currency, coverage_tier)
           values (%s, %s, %s::security_type, %s::exchange_code, 'USD', 'inactive') on conflict (security_id) do nothing""",
        (sec, co, r.security_type, r.exchange),
    )
    conn.execute(
        """insert into security_identifiers (security_id, id_type, value, valid_from, valid_to)
           values (%s, 'ticker', %s, %s, null) on conflict do nothing""",
        (sec, r.ticker, today),
    )
    return co, sec, True


def as_evidence(
    r: Resolved, company_id: str | None, security_id: str | None, created: bool, at: datetime
) -> dict[str, Any]:
    return {
        "status": r.status,
        "cik": r.cik,
        "legal_name": r.legal_name,
        "exchange": r.exchange,
        "sec_exchange": r.sec_exchange,
        "sic": r.sic,
        "sic_description": r.sic_description,
        "fiscal_year_end": r.fiscal_year_end,
        "security_type": r.security_type,
        "industry_template": r.industry_template,
        "company_id": company_id,
        "security_id": security_id,
        "created_drafts": created,
        "source": "sec_company_tickers_exchange + submissions",
        "checked_at": at.isoformat(),
        "notes": r.notes,
    }
