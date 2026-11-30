"""Model lifecycle from Python (DP 3.06; DC §5 model_versions.status; MP §2.2 审批与回滚; AC-20..AC-22; OQ-72).

The lifecycle steps are database functions (migration 0013) so the page and Python run the same checks; this
module calls them as a named actor with a role, like a signed-in user. Nothing here deploys on its own: a passing
gate lets a researcher submit, a reviewer approves, and only a reviewer rolls back.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import numpy as np
from psycopg import pq, sql
from psycopg.types.json import Jsonb

from sr.config import load
from sr.db import Conn
from sr.eval.bootstrap import index_bootstrap
from sr.eval.metrics import CLASSES
from sr.ops.alerts import open_alert
from sr.ops.notify import Notifier
from sr.timeguard import ensure_utc


@contextmanager
def acting_as(conn: Conn, actor: str, role: str) -> Iterator[None]:
    """Run the lifecycle functions as `actor` with app role `role` (same claims a signed-in page user carries).
    Inside an outer transaction this is a savepoint, and SET LOCAL would outlive it: the previous role and claims
    are restored on the way out so the caller's own statements keep running as before (onboarding, DP 3.08)."""
    claims = {"sub": actor, "app_metadata": {"app_role": role}}
    with conn.transaction():
        prev = conn.execute(
            "select current_user as u, current_setting('request.jwt.claims', true) as c"
        ).fetchone()
        conn.execute("set local role authenticated")
        conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
        try:
            yield
        finally:
            if (
                conn.info.transaction_status != pq.TransactionStatus.INERROR
            ):  # else the rollback restores both
                assert prev is not None
                conn.execute(sql.SQL("set local role {}").format(sql.Identifier(prev["u"])))
                conn.execute("select set_config('request.jwt.claims', %s, true)", (prev["c"] or "",))


def _call(conn: Conn, actor: str, role: str, sql: str, args: tuple[Any, ...]) -> Any:
    with acting_as(conn, actor, role):
        r = conn.execute(sql, args).fetchone()
    return next(iter(r.values())) if r else None


def enter_shadow(
    conn: Conn, model_version_id: str, actor: str, role: str = "researcher", note: str | None = None
) -> str:
    return str(_call(conn, actor, role, "select model_enter_shadow(%s, %s)", (model_version_id, note)))


def submit(
    conn: Conn,
    model_version_id: str,
    evaluation_id: str,
    actor: str,
    role: str = "researcher",
    note: str | None = None,
) -> str:
    return str(
        _call(
            conn,
            actor,
            role,
            "select model_submit_for_approval(%s, %s, %s)",
            (model_version_id, evaluation_id, note),
        )
    )


def approve(
    conn: Conn,
    model_version_id: str,
    actor: str,
    note: str,
    role: str = "reviewer",
    audience: str = "internal",
    slices: list[str] | None = None,
) -> str:
    """`audience` above internal needs a passing audience assessment; sliced targets open `slices` only (D-33)."""
    return str(
        _call(
            conn,
            actor,
            role,
            "select model_approve(%s, %s, %s, %s)",
            (model_version_id, note, audience, None if slices is None else Jsonb(slices)),
        )  # fmt: skip
    )


def set_audience(
    conn: Conn,
    deployment_id: str,
    audience: str,
    actor: str,
    note: str,
    slices: list[str] | None = None,
    role: str = "reviewer",
) -> str:
    """Open or narrow the visibility level of the live model (DP 3.10): a new deployment row, the old one superseded."""
    return str(
        _call(
            conn,
            actor,
            role,
            "select deployment_set_audience(%s, %s, %s, %s)",
            (deployment_id, audience, None if slices is None else Jsonb(slices), note),
        )  # fmt: skip
    )


def reject(conn: Conn, model_version_id: str, actor: str, note: str, role: str = "reviewer") -> str:
    return str(_call(conn, actor, role, "select model_reject(%s, %s)", (model_version_id, note)))


def rollback(conn: Conn, deployment_id: str, actor: str, reason: str, role: str = "reviewer") -> str | None:
    r = _call(conn, actor, role, "select deployment_rollback(%s, %s)", (deployment_id, reason))
    return None if r is None else str(r)


def deployed_model(conn: Conn, target_id: str) -> str | None:
    r = conn.execute(
        "select to_model_version_id from model_deployments where target_id = %s::target_id and state = 'active'",
        (target_id,),
    ).fetchone()
    return None if r is None else str(r["to_model_version_id"])


def active_deployment(conn: Conn, target_id: str) -> dict[str, Any] | None:
    r = conn.execute(
        "select * from model_deployments where target_id = %s::target_id and state = 'active'", (target_id,)
    ).fetchone()
    return None if r is None else dict(r)


def check_live_regression(
    conn: Conn, now: datetime, notifier: Notifier | None = None, seed: int = 20261129
) -> dict[str, Any] | None:
    """The live regular_60m model on its recent settled primary forecasts vs its class_frequency baseline (BSS with a
    day-block CI). Significantly worse -> one open gate_regression alert per deployment. Returns the check."""
    dep = active_deployment(conn, "regular_60m")
    if dep is None:
        return None
    cfg = load("gates/gate-0.1")["regression"]
    t = ensure_utc(now, "now").to_pydatetime()
    rows = conn.execute(
        """select p.probabilities, s.outcome_class, sn.session_date, mv.training_run_id
             from predictions p join prediction_runs r using (run_id)
             join model_versions mv on mv.model_version_id = r.model_version_id
             join security_state_snapshots sn on sn.snapshot_id = r.snapshot_id
             join prediction_settlements s on s.prediction_id = p.prediction_id and s.is_reporting_version
                  and s.invalid_reason is null and s.settled_at <= %s
            where r.model_version_id = %s and p.is_primary and p.status = 'settled' and p.published_at >= %s
            order by sn.session_date desc""",
        (t, dep["to_model_version_id"], dep["effective_at"]),
    ).fetchall()
    days = sorted({r["session_date"] for r in rows}, reverse=True)[: int(cfg["window_sessions"])]
    rows = [r for r in rows if r["session_date"] in set(days)]
    out: dict[str, Any] = {"deployment_id": dep["deployment_id"], "n": len(rows), "n_sessions": len(days)}
    if len(rows) < int(cfg["min_rows"]):
        return out | {"status": "too_few_rows"}
    base = conn.execute(
        """select hyperparams -> 'class_frequency' as f from model_versions
            where training_run_id = %s and model_family = 'class_frequency'""",
        (rows[0]["training_run_id"],),
    ).fetchone()
    freq = np.asarray([float(base["f"][c]) for c in CLASSES]) if base else np.full(3, 1 / 3)
    y = np.asarray([CLASSES.index(r["outcome_class"]) for r in rows])
    oh = np.eye(3)[y]
    p = np.asarray([[float(r["probabilities"][c]) for c in CLASSES] for r in rows])
    bm, br = ((p - oh) ** 2).sum(axis=1), ((freq - oh) ** 2).sum(axis=1)
    b = load("gates/gate-0.1")["bootstrap"]
    keys = [str(r["session_date"]) for r in rows]
    est, lo, hi = index_bootstrap(len(rows), keys, lambda ix: float(1 - bm[ix].sum() / br[ix].sum()), seed,
                                  int(b["n_resamples"]), float(b["ci"]))  # fmt: skip
    out |= {"bss": round(est, 4), "ci95": [round(lo, 4), round(hi, 4)]}
    if hi < float(cfg["bss_ci_upper_lt"]):
        aid, _ = open_alert(
            conn, "gate_regression", dep["deployment_id"], "critical",
            f"live model {dep['to_model_version_id']} is worse than its baseline over the last {len(days)} sessions "
            f"(BSS {est:.3f}, 95% CI [{lo:.3f}, {hi:.3f}]); a reviewer decides whether to roll back",
            t, notifier,
        )  # fmt: skip
        return out | {"status": "regression", "alert_id": aid}
    return out | {"status": "ok"}
