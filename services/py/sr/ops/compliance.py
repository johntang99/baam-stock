"""Compliance checks (DP 3.13; DC §10 visibility, data_sources.license_scope; MP 附录 B 疑似泄露材料; OQ-74).

run_checks() reads the content of the last `lookback_days` and writes one immutable compliance_runs row:
- restricted_cited_in_viewer_content: an event analysis (readable by viewers) cites evidence that is not public
  (internal or restricted_review) in evidence_ids, market_explanation or reasoning_trace;
- public_evidence_not_display_licensed: a document version or evidence row marked public whose source's licence
  does not allow display (`display_license_scopes`);
- restricted_in_features: a forecast's run used an event whose only evidence is restricted_review (features and
  public pages must exclude it; sr.features.event_feats.event_times already does);
- restricted_submission_visible: a user submission held as rejected_restricted that is still shared.
Any finding opens a `compliance` alert (the worst check's severity); a clean run resolves it. Checks only read —
re-classifying, removing a citation or obtaining a licence is a person's decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sr.config import load
from sr.db import Conn, jsonb
from sr.ids import new_id
from sr.ops.alerts import open_alert, resolve_alerts
from sr.ops.notify import Notifier
from sr.timeguard import ensure_utc

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


@dataclass(frozen=True)
class ComplianceResult:
    compliance_run_id: str
    status: str
    findings: list[dict[str, Any]]
    checks: list[dict[str, Any]]
    alert_id: str | None


def cfg() -> dict[str, Any]:
    return dict(load("compliance"))


def _cited(conn: Conn, since: datetime, until: datetime) -> tuple[int, list[dict[str, Any]]]:
    n = conn.execute(
        "select count(*) as n from event_analysis_versions where analysis_as_of > %s and analysis_as_of <= %s",
        (since, until),
    ).fetchone()
    rows = conn.execute(
        """with cites as (
             select a.analysis_id, a.security_id, unnest(coalesce(a.evidence_ids, '{}')) as evidence_id, 'evidence_ids' as field
               from event_analysis_versions a where a.analysis_as_of > %(s)s and a.analysis_as_of <= %(u)s
             union all
             select a.analysis_id, a.security_id, x #>> '{}', 'market_explanation'
               from event_analysis_versions a, jsonb_path_query(a.market_explanation, 'lax $.**.evidence_ids[*]') x
              where a.analysis_as_of > %(s)s and a.analysis_as_of <= %(u)s
             union all
             select a.analysis_id, a.security_id, x #>> '{}', 'reasoning_trace'
               from event_analysis_versions a, jsonb_path_query(coalesce(a.reasoning_trace, '{}'), 'lax $.**.evidence_ids[*]') x
              where a.analysis_as_of > %(s)s and a.analysis_as_of <= %(u)s)
           select distinct c.analysis_id, c.security_id, c.evidence_id, c.field, e.visibility::text as visibility
             from cites c join event_evidence e on e.evidence_id = c.evidence_id
            where e.visibility <> 'public'
            order by c.analysis_id, c.evidence_id""",
        {"s": since, "u": until},
    ).fetchall()
    return int(n["n"]) if n else 0, [
        {"object_type": "event_analysis_version", "object_id": r["analysis_id"],
         "detail": {"evidence_id": r["evidence_id"], "visibility": r["visibility"], "field": r["field"],
                    "security_id": r["security_id"]}}
        for r in rows
    ]  # fmt: skip


def _licence(
    conn: Conn, since: datetime, until: datetime, scopes: list[str]
) -> tuple[int, list[dict[str, Any]]]:
    n = conn.execute(
        """select count(*) as n from source_document_versions v
            where v.visibility = 'public' and v.available_at > %s and v.available_at <= %s""",
        (since, until),
    ).fetchone()
    rows = conn.execute(
        """select 'source_document_version' as object_type, v.doc_version_id as object_id, d.source_id,
                  s.license_scope::text as license_scope
             from source_document_versions v join source_documents d using (doc_id) join data_sources s using (source_id)
            where v.visibility = 'public' and s.license_scope::text <> all(%(sc)s)
              and v.available_at > %(s)s and v.available_at <= %(u)s
           union all
           select 'event_evidence', e.evidence_id, d.source_id, s.license_scope::text
             from event_evidence e join source_document_versions v using (doc_version_id)
             join source_documents d on d.doc_id = v.doc_id join data_sources s on s.source_id = d.source_id
            where e.visibility = 'public' and s.license_scope::text <> all(%(sc)s)
              and e.available_at > %(s)s and e.available_at <= %(u)s
            order by 1, 2""",
        {"sc": scopes, "s": since, "u": until},
    ).fetchall()
    return int(n["n"]) if n else 0, [
        {"object_type": r["object_type"], "object_id": r["object_id"],
         "detail": {"source_id": r["source_id"], "license_scope": r["license_scope"]}}
        for r in rows
    ]  # fmt: skip


def _features(conn: Conn, since: datetime, until: datetime) -> tuple[int, list[dict[str, Any]]]:
    n = conn.execute(
        "select count(*) as n from prediction_runs where published_at > %s and published_at <= %s",
        (since, until),
    ).fetchone()
    rows = conn.execute(
        """select distinct r.run_id, a.event_id
             from prediction_runs r
             join event_analysis_versions a on a.analysis_id = any(r.event_analysis_ids)
            where r.published_at > %(s)s and r.published_at <= %(u)s
              and exists (select 1 from event_evidence e where e.event_id = a.event_id)
              and not exists (select 1 from event_evidence e where e.event_id = a.event_id
                                and e.visibility <> 'restricted_review' and e.available_at <= r.published_at)
            order by 1, 2""",
        {"s": since, "u": until},
    ).fetchall()
    return int(n["n"]) if n else 0, [
        {"object_type": "prediction_run", "object_id": r["run_id"], "detail": {"event_id": r["event_id"]}}
        for r in rows
    ]


def _submissions(conn: Conn, since: datetime, until: datetime) -> tuple[int, list[dict[str, Any]]]:
    n = conn.execute(
        "select count(*) as n from user_submissions where submitted_at > %s and submitted_at <= %s",
        (since, until),
    ).fetchone()
    rows = conn.execute(
        """select submission_id from user_submissions
            where status = 'rejected_restricted' and visibility = 'shared' and submitted_at <= %s
            order by submission_id""",
        (until,),
    ).fetchall()
    return int(n["n"]) if n else 0, [
        {"object_type": "user_submission", "object_id": r["submission_id"], "detail": {}} for r in rows
    ]


CHECKS = {
    "restricted_cited_in_viewer_content": lambda conn, s, u, c: _cited(conn, s, u),
    "public_evidence_not_display_licensed": lambda conn, s, u, c: _licence(
        conn, s, u, list(c["display_license_scopes"])
    ),
    "restricted_in_features": lambda conn, s, u, c: _features(conn, s, u),
    "restricted_submission_visible": lambda conn, s, u, c: _submissions(conn, s, u),
}


def run_checks(conn: Conn, as_of: datetime, notifier: Notifier | None = None) -> ComplianceResult:
    c = cfg()
    until = ensure_utc(as_of, "as_of").to_pydatetime()
    since = until - timedelta(days=int(c["lookback_days"]))
    checks, findings = [], []
    worst = None
    for name, spec in c["checks"].items():
        n, found = CHECKS[name](conn, since, until, c)
        sev = str(spec["severity"])
        checks.append({"check": name, "severity": sev, "n_checked": n, "n_findings": len(found)})
        for f in found:
            # citing internal-only evidence is a warning; restricted content keeps the check's severity
            s = "warning" if f["detail"].get("visibility") == "internal" and SEVERITY_RANK[sev] > 1 else sev
            findings.append({"check": name, "severity": s} | f)
            if worst is None or SEVERITY_RANK[s] > SEVERITY_RANK[worst]:
                worst = s
    findings = findings[: int(c["max_findings_listed"])]
    status = "findings" if findings else "pass"
    alert_id = None
    if findings:
        summary = ", ".join(f"{x['check']} {x['n_findings']}" for x in checks if x["n_findings"])
        alert_id, _ = open_alert(conn, "compliance", "compliance", worst or "warning", f"compliance findings: {summary}",
                                 until, notifier)  # fmt: skip
    else:
        resolve_alerts(conn, "compliance", "compliance", until)
    rid = new_id("cpl")
    conn.execute(
        """insert into compliance_runs (compliance_run_id, as_of, config_version, status, checks, findings, alert_id)
           values (%s, %s, %s, %s::compliance_status, %s, %s, %s)""",
        (rid, until, c["version"], status, jsonb(checks), jsonb(findings), alert_id),
    )
    conn.execute(
        """insert into audit_log (audit_id, actor, action, object_type, object_id, detail)
           values (%s, 'system:compliance', 'compliance_run', 'compliance_run', %s, %s)""",
        (new_id("alog"), rid, jsonb({"status": status, "n_findings": len(findings)})),
    )
    return ComplianceResult(rid, status, findings, checks, alert_id)
