"""Company-profile drafts for onboarding stage 2 (DP 2.09; MP §3 A row 2; contract-0.7.5 llm_calls.purpose
`draft_profile`; OQ-64).

The model reads one annual report and lists key metrics, customers, suppliers, competitors, regulators and
geographies, each with a quote copied from the document. Every quote must be found verbatim (code check); one miss
rejects the whole call and nothing reaches the draft. A human reviews and edits the draft before it becomes a
company_profile_versions row. The paid provider is used only when config allows spend (approved run).
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from sr.config import load
from sr.evidence.hashing import sha256_text
from sr.llm.base import CallLogger, CallRecord, CallStatus, ListCallLogger, Mode, prompt_hash

FIELDS = ["key_metric", "customer", "supplier", "competitor", "regulator", "geography"]

PROFILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string", "enum": FIELDS},
                    "value": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["field", "value", "quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

PROFILE_SYSTEM = (
    "You draft a company profile for a research database from one annual report (10-K or 20-F).\n"
    "Rules:\n"
    "- Use only the document between <document> tags; no outside knowledge.\n"
    "- List the metrics the company itself reports as key (key_metric), named customers or customer groups, "
    "suppliers, competitors, regulators that oversee it, and the geographies its revenue comes from.\n"
    "- `quote`: copy the exact characters from the document (findable by string search) that state the item.\n"
    "- `value`: a short name for the item (e.g. 'Data Center revenue', 'TSMC', 'U.S. Department of Commerce').\n"
    "- Leave out anything the document does not state. Never estimate."
)


@dataclass(frozen=True)
class ProfileItem:
    field: str
    value: str
    quote: str
    span: dict[str, int]


@dataclass(frozen=True)
class ProfileDraft:
    status: CallStatus
    items: tuple[ProfileItem, ...]
    call_id: str
    problems: tuple[str, ...] = ()


class ProfileDrafter(Protocol):
    provider: str
    model: str

    def draft_profile(
        self, doc_text: str, doc_version_id: str | None = None, mode: Mode = "live"
    ) -> ProfileDraft: ...


def locate(doc_text: str, raw: list[dict[str, Any]]) -> tuple[list[ProfileItem], list[str]]:
    items, missing = [], []
    for r in raw:
        q = (r.get("quote") or "").strip()
        i = doc_text.find(q) if q else -1
        if i < 0 or r.get("field") not in FIELDS:
            missing.append(f"quote not found or bad field: {q[:80]!r}")
            continue
        items.append(
            ProfileItem(
                str(r["field"]),
                str(r.get("value") or "").strip(),
                q,
                {"char_start": i, "char_end": i + len(q)},
            )
        )
    return items, missing


def _version() -> str:
    return str(load("llm")["prompts"].get("draft_profile", "profile-0.1"))


_FAKE = [
    ("customer", re.compile(r"[^.]*\bcustomers?\b[^.]*\.", re.I)),
    ("supplier", re.compile(r"[^.]*\bsuppl(?:y|ier|iers)\b[^.]*\.", re.I)),
    ("competitor", re.compile(r"[^.]*\bcompet(?:e|itors?|ition)\b[^.]*\.", re.I)),
    ("regulator", re.compile(r"[^.]*\b(?:regulat\w*|export controls?)\b[^.]*\.", re.I)),
    ("geography", re.compile(r"[^.]*\b(?:revenue from|located in|region)\b[^.]*\.", re.I)),
    ("key_metric", re.compile(r"[^.]*\b(?:revenue|gross margin)\b[^.]*\.", re.I)),
]


class FakeProfileDrafter:
    """Deterministic drafts for tests and offline runs: one item per matching sentence (synthetic quality)."""

    provider = "fake"
    model = "fake-profile-0.1"

    def __init__(
        self, logger: CallLogger | None = None, canned: dict[str, list[dict[str, Any]]] | None = None
    ) -> None:
        self.logger = logger or ListCallLogger()
        self.canned = canned or {}

    def draft_profile(
        self, doc_text: str, doc_version_id: str | None = None, mode: Mode = "live"
    ) -> ProfileDraft:
        t0 = time.monotonic()
        raw = self.canned.get(sha256_text(doc_text))
        if raw is None:
            raw, seen = [], set()
            for fld, pat in _FAKE:
                for m in pat.finditer(doc_text):
                    q = m.group(0).strip()
                    if q not in seen:
                        seen.add(q)
                        raw.append({"field": fld, "value": q[:60], "quote": q})
        items, missing = locate(doc_text, raw)
        status: CallStatus = "rejected_validation" if missing else "succeeded"
        v = _version()
        rec = CallRecord(
            purpose="draft_profile",
            provider=self.provider,
            model=self.model,
            prompt_version=v,
            prompt_hash=prompt_hash(PROFILE_SYSTEM, PROFILE_SCHEMA, v),
            input_hash=sha256_text(doc_text),
            mode=mode,
            request_params={"tools": []},
            status=status,
            doc_version_id=doc_version_id,
            output_hash=sha256_text(json.dumps(raw, sort_keys=True)),
            stop_reason="end_turn",
            latency_ms=int((time.monotonic() - t0) * 1000),
        )
        self.logger.log(rec)
        return ProfileDraft(status, () if missing else tuple(items), rec.call_id, tuple(missing))


class ClaudeProfileDrafter:
    """Paid provider. Constructed only when config/onboarding.yaml profile.llm_allow_spend is true (approved)."""

    provider = "anthropic"

    def __init__(self, logger: CallLogger | None = None, client: Any | None = None) -> None:
        if not load("onboarding")["profile"]["llm_allow_spend"] and client is None:
            raise PermissionError(
                "paid profile drafts need approval: set profile.llm_allow_spend after sign-off"
            )
        import anthropic as sdk

        a = load("llm")["anthropic"]
        if load("llm")["rules"]["tools_allowed"]:
            raise ValueError("tools must stay disabled (S3§6)")
        self.model: str = os.environ.get("LLM_MODEL") or a["model"]
        self.max_tokens, self.effort = int(a["max_tokens"]), a["effort"]
        self.logger = logger or ListCallLogger()
        self.client: Any = client if client is not None else sdk.Anthropic()

    def draft_profile(
        self, doc_text: str, doc_version_id: str | None = None, mode: Mode = "live"
    ) -> ProfileDraft:
        v = _version()
        rec = CallRecord(
            purpose="draft_profile",
            provider=self.provider,
            model=self.model,
            prompt_version=v,
            prompt_hash=prompt_hash(PROFILE_SYSTEM, PROFILE_SCHEMA, v),
            input_hash=sha256_text(doc_text),
            mode=mode,
            request_params={
                "model": self.model,
                "max_tokens": self.max_tokens,
                "effort": self.effort,
                "tools": [],
            },
            status="failed",
            doc_version_id=doc_version_id,
        )
        t0 = time.monotonic()
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=PROFILE_SYSTEM,
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": PROFILE_SCHEMA},
                },
                messages=[{"role": "user", "content": f"<document>\n{doc_text}\n</document>"}],
            )
        except Exception as e:  # noqa: BLE001 - recorded; the reviewer can still write the profile by hand
            rec.error = {"code": type(e).__name__, "message": str(e)[:500]}
            rec.latency_ms = int((time.monotonic() - t0) * 1000)
            self.logger.log(rec)
            return ProfileDraft("failed", (), rec.call_id, (rec.error["code"],))
        rec.latency_ms = int((time.monotonic() - t0) * 1000)
        rec.stop_reason = resp.stop_reason
        usage = getattr(resp, "usage", None)
        rec.usage = {
            k: getattr(usage, k)
            for k in ("input_tokens", "output_tokens")
            if getattr(usage, k, None) is not None
        }
        if resp.stop_reason in ("refusal", "max_tokens"):
            rec.status = "refused" if resp.stop_reason == "refusal" else "failed"
            rec.error = {"code": resp.stop_reason, "message": ""}
            self.logger.log(rec)
            return ProfileDraft(rec.status, (), rec.call_id, (resp.stop_reason,))
        text = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), "")
        rec.output_hash = sha256_text(text)
        try:
            raw = json.loads(text)["items"]
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            rec.error = {"code": "bad_json", "message": str(e)[:200]}
            self.logger.log(rec)
            return ProfileDraft("failed", (), rec.call_id, ("bad_json",))
        items, missing = locate(doc_text, raw)
        rec.status = "rejected_validation" if missing else "succeeded"
        self.logger.log(rec)
        return ProfileDraft(rec.status, () if missing else tuple(items), rec.call_id, tuple(missing))
