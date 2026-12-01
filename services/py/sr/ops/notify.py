"""Alert notifications (DP 2.11; OQ-65). `log` by default; Slack webhook or email (Resend API) only when
config/ops.yaml selects them and the environment holds the webhook / key. Sending is outward-facing, so it is
never switched on by code; the transport (`post`) is injectable for tests and no request is made in them."""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sr.config import load

log = logging.getLogger("sr.ops.notify")
RANK = {"info": 0, "warning": 1, "critical": 2}
Post = Callable[[str, dict[str, str], bytes], int]


def http_post(url: str, headers: dict[str, str], body: bytes) -> int:
    # Resend's edge refuses Python-urllib's default user agent (Cloudflare 1010), so name the client
    req = urllib.request.Request(
        url, data=body, headers={"User-Agent": "baam-stock-ops/1.0", **headers}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 (configured https URL)
        return int(r.status)


@dataclass(frozen=True)
class Alert:
    alert_id: str
    severity: str
    kind: str
    ref: str | None
    message: str


class Notifier(Protocol):
    def send(self, a: Alert) -> bool: ...


class LogNotifier:
    def __init__(self) -> None:
        self.sent: list[Alert] = []

    def send(self, a: Alert) -> bool:
        self.sent.append(a)
        log.warning("[%s] %s %s: %s", a.severity, a.kind, a.ref or "-", a.message)
        return True


class SlackNotifier:
    def __init__(self, url: str, post: Post = http_post) -> None:
        self.url, self.post = url, post

    def send(self, a: Alert) -> bool:
        text = f"[{a.severity}] {a.kind} {a.ref or ''}: {a.message}"
        return (
            self.post(self.url, {"content-type": "application/json"}, json.dumps({"text": text}).encode())
            < 300
        )


class EmailNotifier:
    def __init__(self, api_url: str, key: str, sender: str, to: str, post: Post = http_post) -> None:
        self.api_url, self.key, self.sender, self.to, self.post = api_url, key, sender, to, post

    def send(self, a: Alert) -> bool:
        body: dict[str, Any] = {
            "from": self.sender,
            "to": [self.to],
            "subject": f"[baam-stock {a.severity}] {a.kind} {a.ref or ''}",
            "text": a.message,
        }
        headers = {"authorization": f"Bearer {self.key}", "content-type": "application/json"}
        return self.post(self.api_url, headers, json.dumps(body).encode()) < 300


def get_notifier(post: Post = http_post) -> Notifier:
    cfg = load("ops")["notify"]
    ch = os.environ.get("OPS_NOTIFY_CHANNEL") or cfg["channel"]  # the server sets email; dev / tests keep log
    if ch == "slack":
        url = os.environ.get(cfg["slack_webhook_env"], "")
        if not url:
            raise RuntimeError(f"notify.channel=slack but {cfg['slack_webhook_env']} is not set")
        return SlackNotifier(url, post)
    if ch == "email":
        e = cfg["email"]
        vals = {k: os.environ.get(e[k], "") for k in ("api_key_env", "from_env", "to_env")}
        if not all(vals.values()):
            raise RuntimeError(
                "notify.channel=email needs RESEND_API_KEY, RESEND_FROM and OPS_ALERT_EMAIL_TO"
            )
        return EmailNotifier(e["api_url"], vals["api_key_env"], vals["from_env"], vals["to_env"], post)
    return LogNotifier()


def should_notify(severity: str) -> bool:
    return RANK[severity] >= RANK[str(load("ops")["notify"]["min_severity"])]
