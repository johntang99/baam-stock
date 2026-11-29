"""Form 4 (ownershipDocument XML) parser (DP 2.21; DC insider_transactions; AC-48).

Pure parsing: one ParsedTxn per non-derivative and derivative transaction. 10b5-1: the document-level
`aff10b5One` checkbox (forms since 2023) marks every transaction; otherwise a footnote on the transaction that
mentions 10b5-1 does; with neither and no checkbox element the flag is unknown (None).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

from sr.config import load


@dataclass(frozen=True)
class ParsedTxn:
    seq: str  # n1, n2 … (non-derivative), d1 … (derivative)
    issuer_cik: str
    insider_name: str
    insider_role: str
    transaction_code: str
    is_10b5_1: bool | None
    shares: float
    price: float | None
    transaction_date: date


def _text(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    x = el.find(path)
    return x.text.strip() if x is not None and x.text and x.text.strip() else None


def _flag(el: ET.Element | None, path: str) -> bool:
    return (_text(el, path) or "0").lower() in ("1", "true")


def role_of(rel: ET.Element | None) -> str:
    cfg = load("insider")
    roles = []
    if _flag(rel, "isOfficer"):
        title = (_text(rel, "officerTitle") or "Officer").strip()
        mapped = next(
            (r["role"] for r in cfg["officer_titles"] if re.search(r["pattern"], title.lower())), None
        )
        roles.append(mapped or title)
    if _flag(rel, "isDirector"):
        roles.append("Director")
    if _flag(rel, "isTenPercentOwner"):
        roles.append("10% owner")
    if _flag(rel, "isOther"):
        roles.append(_text(rel, "otherText") or "Other")
    return "/".join(roles) or "Unknown"


def parse(xml: bytes) -> list[ParsedTxn]:
    root = ET.fromstring(xml)
    if root.tag != "ownershipDocument":
        raise ValueError(f"not a Form 4 ownershipDocument: <{root.tag}>")
    pattern = re.compile(load("insider")["plan_footnote_pattern"], re.I)
    notes = {f.get("id"): (f.text or "") for f in root.findall("footnotes/footnote")}
    aff = root.find("aff10b5One")
    doc_flag = (
        None
        if aff is None or not (aff.text or "").strip()
        else (aff.text or "").strip().lower() in ("1", "true")
    )
    owner = root.find("reportingOwner")
    name = _text(owner, "reportingOwnerId/rptOwnerName") or "unknown"
    role = role_of(owner.find("reportingOwnerRelationship") if owner is not None else None)
    cik = (_text(root, "issuer/issuerCik") or "").zfill(10)
    out: list[ParsedTxn] = []
    for prefix, path in (
        ("n", "nonDerivativeTable/nonDerivativeTransaction"),
        ("d", "derivativeTable/derivativeTransaction"),
    ):
        for i, t in enumerate(root.findall(path), start=1):
            code = _text(t, "transactionCoding/transactionCode")
            shares = _text(t, "transactionAmounts/transactionShares/value")
            when = _text(t, "transactionDate/value")
            if not code or shares is None or when is None:
                continue
            refs = [f.get("id") for f in t.iter("footnoteId")]
            plan_note = any(pattern.search(notes.get(r, "")) for r in refs)
            flag = True if (doc_flag or plan_note) else (False if doc_flag is False else None)
            price = _text(t, "transactionAmounts/transactionPricePerShare/value")
            out.append(
                ParsedTxn(
                    f"{prefix}{i}",
                    cik,
                    name,
                    role,
                    code.upper(),
                    flag,
                    float(shares),
                    float(price) if price is not None else None,
                    date.fromisoformat(when[:10]),
                )
            )
    return out
