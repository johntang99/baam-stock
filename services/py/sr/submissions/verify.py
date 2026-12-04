"""User submissions: category suggestion and verification (DP 2.27; D-47; DC user_submissions; AC-59, AC-60; OQ-71).

A submission is created by the page (`submit_user_submission`, migration 0012) and verified here by the worker
(`ingest_doc` job with a `submission_id`). Checks, in order (DC verification.checks):
link_reachable -> mnpi_screen -> duplicate_check -> domain_reputation -> origin_traced -> content_matches_origin
-> timestamp_consistent. Status:
- fetch failed (404, unreachable, refused URL)            -> fetch_failed
- suspected non-public material                           -> rejected_restricted (compliance review; never continued)
- same normalised content as an item already in the system -> duplicate (duplicate_of_item_id)
- origin traced (a primary-source link, or a media page citing one) and the content and time agree
                                                           -> verified_primary
- an established media page without a traced origin       -> media_level
- anything else, including text without a link            -> unverified
The item enters step 1 as a `collection_items` row (channel user_submission) in its own collection run
(`col_sub_<submission>`), with `received_at = available_at = submitted_at` (never back-dated).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from sr.config import load
from sr.db import Conn, jsonb
from sr.evidence.classify import mentions
from sr.evidence.hashing import sha256_text
from sr.evidence.screening import screen
from sr.ids import new_id
from sr.submissions.fetch import Fetched, FetchError, LinkFetcher, check_public_url
from sr.timeguard import ensure_utc

SUBMISSION_RUN_PREFIX = "col_sub_"  # their own collection runs: never a security's latest run or watermark
TERMINAL = (
    "verified_primary",
    "media_level",
    "unverified",
    "duplicate",
    "rejected_restricted",
    "fetch_failed",
)
DISPOSITION = {
    "verified_primary": "kept",
    "media_level": "kept",
    "unverified": "pending_review",
    "duplicate": "duplicate",
    "rejected_restricted": "excluded_restricted",
    "fetch_failed": "fetch_failed",
}
RESTRICTED_PLACEHOLDER = "[Restricted material: under compliance review; content hidden]"


def suggest_categories(text: str) -> list[dict[str, Any]]:
    """Multi-label suggestions [{category, confidence}] from the collection keywords, strongest first."""
    cfg = load("submissions")["categories"]
    low = text.lower()
    out = []
    for cat, kws in load("collection")["categories"].items():
        hits = sum(low.count(k) for k in kws)
        if hits:
            conf = min(float(cfg["cap"]), float(cfg["base"]) + float(cfg["per_hit"]) * hits)
            out.append({"category": cat, "confidence": round(conf, 2)})
    return sorted(out, key=lambda x: (-x["confidence"], x["category"]))


def final_categories(user: Iterable[str], suggested: list[dict[str, Any]]) -> list[str]:
    th = float(load("submissions")["categories"]["threshold"])
    out = list(dict.fromkeys(user))
    out += [s["category"] for s in suggested if s["confidence"] >= th and s["category"] not in out]
    return out or ["other"]


def _domain_kind(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    d = load("submissions")["domains"]

    def under(names: list[str]) -> bool:
        return any(host == n or host.endswith("." + n) for n in names)

    return "primary" if under(d["primary"]) else "media" if under(d["media"]) else "unknown"


_ORIGIN_SOURCES = {
    "sec.gov": "src_sec_edgar",
    "federalregister.gov": "src_federal_register",
    "courtlistener.com": "src_courtlistener",
}


def _origin_source(url: str) -> str | None:
    """The configured data source the original belongs to (company IR pages -> src_company_ir), else None."""
    host = (urlparse(url).hostname or "").lower()
    for dom, sid in _ORIGIN_SOURCES.items():
        if host == dom or host.endswith("." + dom):
            return sid
    return "src_company_ir" if host.startswith(("ir.", "investor", "nvidianews.")) else None


_TERM = re.compile(r"\d[\d,.]*%?|[a-z][a-z-]{6,}")


def _terms(text: str) -> set[str]:
    return {t.strip(".,") for t in _TERM.findall(text.lower())}


@dataclass(frozen=True)
class Verified:
    submission_id: str
    status: str
    item_id: str
    final_categories: list[str]
    missed_by_system: bool | None


def _check(name: str, ok: bool | None, note: str = "") -> dict[str, Any]:
    return {"check": name, "result": "n_a" if ok is None else "pass" if ok else "fail", "note": note}


def _duplicate_of(conn: Conn, security_ids: list[str], h: str, submission_id: str) -> str | None:
    """An item already in the system with the same normalised content: a collected document version or an
    earlier user submission's item."""
    row = conn.execute(
        """select ci.item_id from source_document_versions v join collection_items ci using (doc_version_id)
            join collection_runs cr using (collection_run_id)
            where v.content_hash = %s and cr.security_id = any(%s) order by ci.item_id limit 1""",
        (h, security_ids),
    ).fetchone()
    if row:
        return str(row["item_id"])
    row = conn.execute(
        """select item_id from user_submissions where submission_id <> %s and item_id is not null
             and verification ->> 'content_hash' = %s and security_ids && %s
             and status in ('verified_primary', 'media_level', 'unverified')
           order by submitted_at limit 1""",
        (submission_id, h, security_ids),
    ).fetchone()
    return str(row["item_id"]) if row else None


def _collected(conn: Conn, url: str | None) -> bool:
    if not url:
        return False
    return (
        conn.execute("select 1 from source_documents where canonical_url = %s limit 1", (url,)).fetchone()
        is not None
    )


def verify_submission(conn: Conn, submission_id: str, fetcher: LinkFetcher, now: datetime) -> Verified:
    """Verifies one submission and writes its collection item. Idempotent: a finished submission is returned."""
    sub = conn.execute("select * from user_submissions where submission_id = %s", (submission_id,)).fetchone()
    if sub is None:
        raise KeyError(submission_id)
    sub = dict(sub)
    if sub["status"] in TERMINAL and sub["item_id"]:
        return Verified(
            submission_id,
            sub["status"],
            sub["item_id"],
            list(sub["final_categories"]),
            sub["missed_by_system"],
        )
    t = ensure_utc(now, "now").to_pydatetime()
    at = sub["submitted_at"]
    secs = list(sub["security_ids"])
    checks: list[dict[str, Any]] = []
    ver: dict[str, Any] = {"fetched_ok": False, "rule_version": load("submissions")["version"]}
    page: Fetched | None = None
    origin: Fetched | None = None
    status = ""
    if sub["input_kind"] == "link":
        try:
            check_public_url(sub["url"], resolve=False)
            page = fetcher.fetch(sub["url"])
            ver |= {"fetched_ok": True, "http_status": page.http_status, "canonical_url": page.url}
            checks.append(_check("link_reachable", True, f"http {page.http_status}"))
        except FetchError as e:
            ver["http_status"] = e.http_status
            checks.append(_check("link_reachable", False, str(e)))
            status = "fetch_failed"
        body = (page.text if page else "") + " " + (sub["user_note"] or "")
    else:  # text (files are not accepted yet, OQ-71)
        checks.append(_check("link_reachable", None, "no link"))
        body = sub["text"] or ""
    content = page.text if page else (sub["text"] or "")
    h = sha256_text(content) if content else sha256_text(sub["url"] or "")
    ver["content_hash"] = h
    suggested = suggest_categories(body)
    finals = final_categories(sub["user_categories"], suggested)
    dup: str | None = None
    if not status:
        scr = screen(body, "public")
        checks.append(_check("mnpi_screen", not scr.reasons, ", ".join(scr.reasons)))
        if scr.reasons:
            status = "rejected_restricted"
    if not status:
        dup = _duplicate_of(conn, secs, h, submission_id)
        checks.append(_check("duplicate_check", dup is None, f"duplicate of {dup}" if dup else ""))
        if dup:
            status, ver["duplicate_of_item_id"] = "duplicate", dup
    if not status and page is not None:
        kind = _domain_kind(page.url)
        checks.append(_check("domain_reputation", kind != "unknown", kind))
        if kind == "primary":
            origin = page
        else:  # trace an original source cited by the page
            for link in page.raw_links:
                if _domain_kind(link) != "primary":
                    continue
                try:
                    origin = fetcher.fetch(link)
                    break
                except FetchError:
                    continue
        checks.append(
            _check("origin_traced", origin is not None, origin.url if origin else "no original source")
        )
        if origin is not None:
            ver |= {"origin_url": origin.url, "origin_source_id": _origin_source(origin.url)}
            shared = len(_terms(page.text) & _terms(origin.text)) if origin is not page else 999
            matches = shared >= int(load("submissions")["content_match"]["min_shared_terms"])
            checks.append(_check("content_matches_origin", matches, f"shared terms {min(shared, 999)}"))
            pub = origin.published_at
            if pub is not None:
                ver["origin_published_at"] = ensure_utc(pub, "origin_published_at").isoformat()
            timely = pub is None or ensure_utc(pub, "origin_published_at").to_pydatetime() <= at
            checks.append(
                _check(
                    "timestamp_consistent",
                    timely,
                    "origin before submission" if timely else "origin after submission",
                )
            )
            ver["independent_origin_key"] = sha256_text(origin.url)[:16]
            status = (
                "verified_primary"
                if matches and timely
                else ("media_level" if kind == "media" else "unverified")
            )
        else:
            status = "media_level" if kind == "media" else "unverified"
    if not status:
        status = "unverified"  # text only: nothing to trace
    ver["checks"] = checks
    missed: bool | None = None
    if status == "verified_primary":
        last = conn.execute(
            f"""select max(window_to) w from collection_runs where security_id = any(%s) and window_to <= %s
                 and collection_run_id not like '{SUBMISSION_RUN_PREFIX}%%'""",
            (secs, at),
        ).fetchone()
        pub = ver.get("origin_published_at")
        missed = bool(
            last
            and last["w"]
            and pub
            and datetime.fromisoformat(pub) < last["w"]
            and not _collected(conn, ver.get("origin_url"))
        )  # the original existed before our last run and we never collected it: a coverage gap (DC)
    item_id = _write_item(conn, sub, status, finals, suggested, page, ver, dup, t)
    conn.execute(
        """update user_submissions set status = %s::submission_status, verification = %s, system_categories = %s,
             final_categories = %s, item_id = %s, missed_by_system = %s,
             visibility = case when %s in ('verified_primary', 'media_level') then 'shared'::submission_visibility
                               else visibility end
           where submission_id = %s""",
        (status, jsonb(ver), jsonb(suggested), finals, item_id, missed, status, submission_id),
    )
    return Verified(submission_id, status, item_id, finals, missed)


def _write_item(
    conn: Conn,
    sub: dict[str, Any],
    status: str,
    finals: list[str],
    suggested: list[dict[str, Any]],
    page: Fetched | None,
    ver: dict[str, Any],
    dup: str | None,
    now: datetime,
) -> str:
    src = load("submissions")["source_id"]
    sec = sub["security_ids"][0]
    run_id = f"{SUBMISSION_RUN_PREFIX}{sub['submission_id'].removeprefix('sub_').lower()}"
    restricted = status == "rejected_restricted"
    raw_title = (page.title if page and page.title else None) or (sub["text"] or sub["url"] or "")[:120]
    conf = next(
        (s["confidence"] for s in suggested if s["category"] == finals[0]),
        1.0 if finals[0] in sub["user_categories"] else None,
    )
    item = {
        "item_id": new_id("ci"),
        "collection_run_id": run_id,
        "source_id": src,
        "channel": "user_submission",
        "submission_id": sub["submission_id"],
        "submitted_by": sub["submitted_by"],
        "category": finals[0],
        "category_confidence": conf,
        "title": RESTRICTED_PLACEHOLDER if restricted else raw_title,
        "snippet": None if restricted else (sub["user_note"] or None),
        "doc_version_id": None,
        "mentions": []
        if restricted
        else list(mentions(raw_title + " " + (page.text[:2000] if page else sub["text"] or ""))),
        "disposition": DISPOSITION[status],
        "duplicate_of": dup,
        "exclusion_reason": {
            "rejected_restricted": "Suspected non-public material; sent to compliance review",
            "fetch_failed": f"The link could not be opened ({ver.get('http_status') or 'unreachable'})",
            "unverified": "Provided by a user, unverified",
        }.get(status),
        "relevance": None,
        "linked_event_id": None,
        "linked_evidence_ids": [],
        "occurred_at": None,
        "source_published_at": ver.get("origin_published_at"),
        "source_published_precision": "s" if ver.get("origin_published_at") else None,
        "received_at": sub["submitted_at"],
        "available_at": sub["submitted_at"],  # never back-dated to the original's time (D-47)
    }
    from sr.evidence.collection_log import counts_from_items

    conn.execute(
        """insert into collection_runs (collection_run_id, pipeline_run_id, snapshot_id, security_id, window_from, window_to,
             sources_polled, counts, started_at, finished_at) values (%s, null, null, %s, %s, %s, %s, %s, %s, %s)
           on conflict (collection_run_id) do nothing""",
        (
            run_id,
            sec,
            sub["submitted_at"],
            sub["submitted_at"],
            jsonb(
                [
                    {
                        "source_id": src,
                        "channel": "user_submission",
                        "status": "ok" if status != "fetch_failed" else "error",
                        "items_fetched": 1,
                    }
                ]
            ),
            jsonb(counts_from_items([item])),
            now,
            now,
        ),
    )
    cols = list(item)
    conn.execute(
        f"insert into collection_items ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
        [item[c] for c in cols],
    )
    return str(item["item_id"])


@dataclass(frozen=True)
class UserItem:
    submission_id: str
    item_id: str
    status: str
    title: str
    submitted_at: datetime


def user_items(conn: Conn, submission_ids: list[str], as_of: datetime) -> list[UserItem]:
    """The submissions a supplement run brings in, as visible at as_of. Reading one submitted after as_of is an
    error (replay: a user item is invisible before its submission time, D-47)."""
    a = ensure_utc(as_of, "as_of").to_pydatetime()
    rows = conn.execute(
        """select s.submission_id, s.status::text as status, s.submitted_at, s.item_id, ci.title
             from user_submissions s left join collection_items ci using (item_id)
            where s.submission_id = any(%s) order by s.submitted_at, s.submission_id""",
        (submission_ids,),
    ).fetchall()
    late = [r["submission_id"] for r in rows if r["submitted_at"] > a]
    if late:
        from sr.timeguard import LookaheadError

        raise LookaheadError(f"submissions {late} were submitted after as_of {a.isoformat()}")
    return [
        UserItem(r["submission_id"], r["item_id"], r["status"], r["title"] or "", r["submitted_at"])
        for r in rows
        if r["item_id"] and r["status"] in TERMINAL
    ]
