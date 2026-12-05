"""OQ-96: Alpaca free news as an evidence source. Vendor items here are synthetic / 虚构; no network."""

from __future__ import annotations

import urllib.parse
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from sr.evidence.ingest import ingest
from sr.evidence.sources.alpaca_news import AlpacaNewsSource, enabled
from sr.marketdata.move_watch import MoveWatch
from sr.ops.notify import LogNotifier

NOW = datetime(2026, 12, 4, 13, 30, tzinfo=UTC)


def item(
    i: int, created: str, symbols: list[str], headline: str = "Synthetic headline", summary: str = ""
) -> dict:
    return {"id": i, "created_at": created, "updated_at": created, "symbols": symbols, "headline": headline,
            "summary": summary, "content": "", "source": "synthetic", "url": f"https://news.synthetic.test/{i}"}  # fmt: skip


class FakeHttp:
    """Serves `items` filtered by symbols / start / end, `per_page` at a time (synthetic)."""

    def __init__(self, items: list[dict], per_page: int = 2) -> None:
        self.items, self.per_page, self.calls = items, per_page, 0

    def __call__(self, url: str) -> dict[str, Any]:
        self.calls += 1
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        want = set(q["symbols"].split(","))
        got = [n for n in self.items if want & set(n["symbols"]) and n["created_at"] >= q["start"]]
        if "end" in q:
            got = [n for n in got if n["created_at"] <= q["end"]]
        off = int(q.get("page_token", "0"))
        page = got[off : off + self.per_page]
        nxt = str(off + self.per_page) if off + self.per_page < len(got) else None
        return {"news": page, "next_page_token": nxt}


ITEMS = [
    item(1, "2026-12-04T12:00:00Z", ["ORCL"], "Oracle falls on OpenAI concerns (synthetic)"),
    item(2, "2026-12-04T12:01:00Z", ["NVDA", "AMD"], "Chip names slide (synthetic)", "Summary text."),
    item(3, "2026-12-04T12:30:00Z", ["MU"], "Micron price target (synthetic)"),
    item(4, "2026-12-04T13:00:00Z", ["NVDA"], "Later NVDA item (synthetic)"),
]


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SR_ALPACA_NEWS", "1")


def test_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SR_ALPACA_NEWS", raising=False)
    assert not enabled()
    with pytest.raises(RuntimeError, match="off"):
        AlpacaNewsSource(http=FakeHttp(ITEMS)).poll(NOW - timedelta(hours=2))


def test_poll_keeps_covered_tickers_and_stamps_first_fetch(on: None) -> None:
    http = FakeHttp(ITEMS)
    docs = AlpacaNewsSource(http=http, clock=lambda: NOW).poll(NOW - timedelta(hours=2))
    assert http.calls == 2  # 3 covered-or-not items matched the symbol filter -> two pages
    assert [d.external_ref for d in docs] == ["alpaca_news:2", "alpaca_news:3", "alpaca_news:4"]
    d = docs[0]
    assert d.subject_company_ids == ("co_nvda", "co_amd") and d.source_id == "src_alpaca_news"
    assert d.received_at == NOW and d.source_published_precision == "s"
    assert d.source_published_at == datetime(2026, 12, 4, 12, 1, tzinfo=UTC)
    assert d.content == b"Chip names slide (synthetic)\n\nSummary text." and d.content_type == "text/plain"


def test_headlines_never_after_the_alert_time(on: None) -> None:
    """Negative as_of test: an item created after `at` is never returned, even if the vendor sends it."""

    class Leaky(FakeHttp):
        def __call__(self, url: str) -> dict[str, Any]:
            return {"news": list(self.items), "next_page_token": None}  # ignores start / end

    src = AlpacaNewsSource(http=Leaky(ITEMS))
    at = datetime(2026, 12, 4, 12, 45, tzinfo=UTC)
    hs = src.headlines("NVDA", at, 180)
    assert [h["headline"] for h in hs][0] == "Micron price target (synthetic)"
    assert all(h["created_at"] <= "2026-12-04T12:45:00Z" for h in hs)


def test_move_alert_lists_headlines_and_survives_news_errors(tmp_path) -> None:
    from tests.test_alpaca_live import OPEN, _feed

    now = {"t": OPEN}
    n = LogNotifier()
    w = MoveWatch(["NVDA"], lambda: now["t"], notifier=n, out_dir=tmp_path)
    w.headlines = lambda tk, at: [
        {"created_at": "2026-12-01T14:40:00Z", "headline": f"{tk} story (synthetic)"}
    ]
    end = OPEN + timedelta(minutes=30)
    _feed(w, end, {OPEN: 100.0, OPEN + timedelta(minutes=20): 96.0})
    t = OPEN + timedelta(minutes=1)
    while t <= end:
        now["t"] = t
        w.step(t)
        t += timedelta(seconds=15)
    assert n.sent and "NVDA story (synthetic)" in n.sent[0].message and "09:40 ET" in n.sent[0].message
    assert w.hits[0]["headlines"][0]["headline"] == "NVDA story (synthetic)"

    def boom(tk: str, at: datetime) -> list[dict[str, Any]]:
        raise OSError("network down")

    w2 = MoveWatch(["NVDA"], lambda: now["t"], notifier=LogNotifier())
    w2.headlines = boom
    _feed(w2, end, {OPEN: 100.0, OPEN + timedelta(minutes=20): 96.0})
    t = OPEN + timedelta(minutes=1)
    hits = []
    while t <= end:
        now["t"] = t
        hits += w2.step(t)
        t += timedelta(seconds=15)
    assert hits and "headlines" not in hits[0]


@pytest.mark.usefixtures("doc_storage")
def test_ingest_dedupes_and_records_edits_as_corrections(conn, doc_storage, on: None) -> None:  # type: ignore[no-untyped-def]
    src = AlpacaNewsSource(http=FakeHttp(ITEMS), clock=lambda: NOW)
    first = [ingest(conn, d, NOW, doc_storage) for d in src.poll(NOW - timedelta(hours=2))]
    assert [r.status for r in first] == ["new", "new", "new"]
    again = [ingest(conn, d, NOW, doc_storage) for d in src.poll(NOW - timedelta(hours=2))]
    assert {r.status for r in again} == {"duplicate"}
    edited = [dict(n) for n in ITEMS]
    edited[1]["summary"] = "Summary text, updated."
    later = NOW + timedelta(minutes=5)
    src2 = AlpacaNewsSource(http=FakeHttp(edited), clock=lambda: later)
    res = [ingest(conn, d, later, doc_storage) for d in src2.poll(NOW - timedelta(hours=2))]
    assert [r.status for r in res] == ["correction", "duplicate", "duplicate"]
    row = conn.execute(
        """select v.received_at, v.source_published_at from source_document_versions v join source_documents d
            using (doc_id) where d.external_ref = 'alpaca_news:2' order by v.version"""
    ).fetchall()
    assert [r["received_at"] for r in row] == [NOW, later]  # visible from the fetch, not the vendor time


@pytest.mark.usefixtures("doc_storage")
def test_titles_view_and_fill_once_guard(conn, doc_storage, on: None) -> None:  # type: ignore[no-untyped-def]
    """contract-1.7 (OQ-97): ingest stores the headline; stock_headlines serves the newest version per security;
    an empty title can be filled once (backfill), a set title never changes."""
    import psycopg

    from sr.evidence.sources.alpaca_news import backfill_titles

    src = AlpacaNewsSource(http=FakeHttp(ITEMS), clock=lambda: NOW)
    for d in src.poll(NOW - timedelta(hours=2)):
        ingest(conn, d, NOW, doc_storage)
    rows = conn.execute(
        "select security_id, title from stock_headlines order by source_published_at, security_id"
    ).fetchall()
    assert [(r["security_id"], r["title"]) for r in rows] == [
        ("sec_amd", "Chip names slide (synthetic)"),
        ("sec_nvda", "Chip names slide (synthetic)"),
        ("sec_mu", "Micron price target (synthetic)"),
        ("sec_nvda", "Later NVDA item (synthetic)"),
    ]
    # a row from before the column: title null -> backfilled from the stored text, once
    dv = conn.execute(
        "select doc_version_id from source_document_versions where title = 'Later NVDA item (synthetic)'"
    ).fetchone()["doc_version_id"]
    conn.execute("alter table source_document_versions disable trigger source_document_versions_guard")
    conn.execute("update source_document_versions set title = null where doc_version_id = %s", (dv,))
    conn.execute("alter table source_document_versions enable trigger source_document_versions_guard")
    assert backfill_titles(conn, doc_storage) == 1
    assert backfill_titles(conn, doc_storage) == 0
    t = conn.execute("select title from source_document_versions where doc_version_id = %s", (dv,)).fetchone()
    assert t["title"] == "Later NVDA item (synthetic)"
    with pytest.raises(psycopg.errors.RaiseException, match="already set"):
        conn.execute("update source_document_versions set title = 'changed' where doc_version_id = %s", (dv,))
