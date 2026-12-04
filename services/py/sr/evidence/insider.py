"""Insider transactions from Form 4 (DP 2.21; AC-48; DC insider_transactions; OQ-67).

store_form4(): parses a stored Form 4 document and writes one append-only row per transaction (txn_id =
accession + sequence, so a re-run is a no-op); filed_at = EDGAR acceptance time (the document's
source_published_at), available_at = when the system had it. Features and evidence use only P / S outside a
10b5-1 plan; every code is listed for display.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sr.config import load
from sr.db import Conn
from sr.evidence.form4 import parse
from sr.evidence.replay import PointInTimeReader
from sr.evidence.storage import LocalDocStorage
from sr.timeguard import ensure_utc


def _security_for(conn: Conn, company_ids: list[str], issuer_cik: str) -> str | None:
    r = conn.execute(
        """select s.security_id from securities s join companies c using (company_id)
            where (c.company_id = any(%s) or c.cik = %s) order by s.security_id limit 1""",
        (company_ids, issuer_cik),
    ).fetchone()
    return r["security_id"] if r else None


def store_form4(
    conn: Conn, doc_version_id: str, now: datetime, storage: LocalDocStorage | None = None
) -> list[str]:
    reader = PointInTimeReader(conn, now)
    v = reader.version(doc_version_id)  # refuses a document not yet available at `now`
    d = conn.execute(
        "select external_ref, subject_company_ids from source_documents where doc_id = %s", (v["doc_id"],)
    ).fetchone()
    assert d is not None
    if not v["storage_path"]:
        raise ValueError(f"{doc_version_id}: no stored content")
    if v["source_published_at"] is None:
        raise ValueError(f"{doc_version_id}: Form 4 without an EDGAR acceptance time")
    txns = parse((storage or LocalDocStorage()).get(v["storage_path"]))
    accession = str(d["external_ref"])
    avail = v["simulated_available_at"] or v["available_at"]
    out = []
    for t in txns:
        sec = _security_for(conn, list(d["subject_company_ids"] or []), t.issuer_cik)
        if sec is None:
            raise ValueError(f"{accession}: issuer CIK {t.issuer_cik} is not a covered company")
        tid = f"itx_{accession}_{t.seq}"
        r = conn.execute(
            """insert into insider_transactions (txn_id, security_id, insider_name, insider_role, transaction_code,
                 is_10b5_1, shares, price, transaction_date, filed_at, accession_no, available_at)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (txn_id) do nothing returning txn_id""",
            (
                tid,
                sec,
                t.insider_name,
                t.insider_role,
                t.transaction_code,
                t.is_10b5_1,
                t.shares,
                t.price,
                t.transaction_date,
                v["source_published_at"],
                accession,
                avail,
            ),
        ).fetchone()
        if r:
            out.append(tid)
    return out


def _rows(conn: Conn, security_id: str, as_of: datetime, days: int | None) -> list[dict[str, Any]]:
    t = ensure_utc(as_of, "as_of").to_pydatetime()
    since = t - timedelta(days=days) if days else None
    return [
        dict(r)
        for r in conn.execute(
            """select * from insider_transactions where security_id = %s and available_at <= %s
                 and (%s::timestamptz is null or filed_at >= %s)
               order by filed_at, accession_no, left(split_part(txn_id, '_', 3), 1) desc,
                        length(split_part(txn_id, '_', 3)), split_part(txn_id, '_', 3)""",
            (security_id, t, since, since),
        )
    ]


def qualifies(r: dict[str, Any]) -> bool:
    return r["transaction_code"] in load("insider")["feature_codes"] and r["is_10b5_1"] is not True


def insider_display(
    conn: Conn, security_id: str, as_of: datetime, days: int | None = None
) -> list[dict[str, Any]]:
    """Every transaction known at as_of, each marked whether it counts (A/M/F are display-only)."""
    return [r | {"counts": qualifies(r)} for r in _rows(conn, security_id, as_of, days)]


def insider_evidence(conn: Conn, security_id: str, as_of: datetime) -> list[dict[str, Any]]:
    days = int(load("insider")["feature_window_days"])
    out = []
    for r in _rows(conn, security_id, as_of, days):
        if not qualifies(r):
            continue
        verb = "bought" if r["transaction_code"] == "P" else "sold"
        plan = "" if r["is_10b5_1"] is False else " (10b5-1 plan not stated)"
        px = f" @ {float(r['price']):.2f}" if r["price"] is not None else ""
        out.append(
            {
                "txn_id": r["txn_id"],
                "accession_no": r["accession_no"],
                "filed_at": r["filed_at"],
                "claim": f"{r['insider_name']} ({r['insider_role']}) {verb} {float(r['shares']):,.0f} shares on the open market{px}{plan}",
            }
        )
    return out


def insider_features(conn: Conn, security_id: str, as_of: datetime) -> dict[str, Any]:
    """Point-in-time Form 4 features over the window: P/S outside 10b5-1 plans only."""
    days = int(load("insider")["feature_window_days"])
    q = [r for r in _rows(conn, security_id, as_of, days) if qualifies(r)]
    buy = [r for r in q if r["transaction_code"] == "P"]
    sell = [r for r in q if r["transaction_code"] == "S"]

    def val(rs: list[dict[str, Any]]) -> float:
        return sum(float(r["shares"]) * float(r["price"] or 0) for r in rs)

    return {
        "window_days": days,
        "n_buys": len(buy),
        "n_sells": len(sell),
        "net_shares": sum(float(r["shares"]) for r in buy) - sum(float(r["shares"]) for r in sell),
        "net_value_usd": val(buy) - val(sell),
        "n_buyers": len({r["insider_name"] for r in buy}),
    }


def form4_analyzer(conn: Conn, doc_version_id: str, now: datetime) -> list[str]:
    """analyze_event handler for insider_filing documents: stores the transactions; no event is created."""
    store_form4(conn, doc_version_id, now)
    return []
