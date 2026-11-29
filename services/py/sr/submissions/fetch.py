"""Link fetchers for user submissions (DP 2.27; D-47).

`ArchiveLinkFetcher` serves recorded pages (tests, replay; SYNTHETIC fixtures). `HttpLinkFetcher` fetches a
user-supplied URL live with guards, because the URL is untrusted input: http(s) only, no credentials in the URL,
the host must resolve to public addresses only (no loopback / private / link-local / reserved ranges — server-side
request forgery), redirects are re-checked hop by hop, a size cap and a timeout, and a generic client name (no
operator contact details are sent to arbitrary sites).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from urllib.parse import urljoin, urlparse

from sr.evidence.hashing import normalized_text

_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


@dataclass(frozen=True)
class Fetched:
    url: str  # final URL after redirects
    http_status: int
    content_type: str
    text: str  # normalised text
    title: str | None
    published_at: datetime | None = None  # from the page (meta) or the archive record
    raw_links: tuple[str, ...] = ()  # absolute hrefs found on the page (origin tracing)


class FetchError(Exception):
    def __init__(self, message: str, http_status: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status


class LinkFetcher(Protocol):
    def fetch(self, url: str) -> Fetched: ...


_HREF = re.compile(r"""href\s*=\s*["']([^"'#\s]+)""", re.I)
_BARE = re.compile(r"https?://[^\s\"'<>)]+")


def links_in(base: str, body: str) -> tuple[str, ...]:
    out: list[str] = []
    for h in _HREF.findall(body) + _BARE.findall(body):
        u = urljoin(base, h)
        if u.startswith(("http://", "https://")) and u not in out:
            out.append(u)
    return tuple(out)


def parse(
    url: str, status: int, content_type: str, body: bytes, published_at: datetime | None = None
) -> Fetched:
    raw = body.decode("utf-8", errors="replace")
    m = _TITLE.search(raw) if "html" in content_type else None
    title = normalized_text(m.group(1).encode(), "text/html") if m else None
    return Fetched(
        url,
        status,
        content_type,
        normalized_text(body, content_type),
        title,
        published_at,
        links_in(url, raw),
    )


class ArchiveLinkFetcher:
    """{url: (status, content_type, body, published_at)}; an absent URL is a 404."""

    def __init__(self, pages: dict[str, tuple[int, str, str, datetime | None]]) -> None:
        self.pages = pages
        self.requests: list[str] = []

    def fetch(self, url: str) -> Fetched:
        self.requests.append(url)
        if url not in self.pages:
            raise FetchError("not found", 404)
        status, ctype, body, pub = self.pages[url]
        if status >= 400:
            raise FetchError(f"http {status}", status)
        return parse(url, status, ctype, body.encode(), pub)


def check_public_url(url: str, resolve: bool = True) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https"):
        raise FetchError(f"scheme {u.scheme!r} not allowed")
    if not u.hostname or u.username or u.password:
        raise FetchError("host required; credentials in URLs are not allowed")
    if u.port not in (None, 80, 443):
        raise FetchError(f"port {u.port} not allowed")
    host = u.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise FetchError(f"{host} is not a public host")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None and (not literal.is_global or literal.is_multicast):
        raise FetchError(f"{host} is not a public address")
    if not resolve:
        return
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except OSError as e:
        raise FetchError(f"cannot resolve {u.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise FetchError(f"{u.hostname} resolves to a non-public address")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # type: ignore[no-untyped-def]
        return None  # handled by HttpLinkFetcher so every hop is checked


class HttpLinkFetcher:
    def __init__(self, timeout_s: float = 10.0, max_bytes: int = 5_000_000, max_redirects: int = 4) -> None:
        self.timeout_s, self.max_bytes, self.max_redirects = timeout_s, max_bytes, max_redirects
        self._opener = urllib.request.build_opener(_NoRedirect)

    def fetch(self, url: str) -> Fetched:
        for _ in range(self.max_redirects + 1):
            check_public_url(url)
            req = urllib.request.Request(
                url, headers={"User-Agent": "baam-stock-verifier/0.1", "Accept-Encoding": "identity"}
            )
            try:
                with self._opener.open(req, timeout=self.timeout_s) as r:  # noqa: S310 (checked above)
                    body = r.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        raise FetchError("page too large")
                    return parse(r.geturl(), r.status, r.headers.get_content_type(), body)
            except urllib.error.HTTPError as e:
                if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                    url = urljoin(url, e.headers["Location"])
                    continue
                raise FetchError(f"http {e.code}", e.code) from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                raise FetchError(f"unreachable: {type(e).__name__}") from e
        raise FetchError("too many redirects")
