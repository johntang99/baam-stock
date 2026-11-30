"""Trader tests: a throwaway Postgres (TEST_DATABASE_URL) with every migration and seed, and a SYNTHETIC research side
(daily bars, a live close_5d model, an approved signal definition and its signals). No broker, no money (虚构)."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from trader.core import ET, is_session, session_close

ROOT = Path(__file__).resolve().parents[3]
SECS = ["sec_nvda", "sec_amd", "sec_soxx"]
RULES = {"entry": {"target": "close_5d", "min_prob": 0.5, "min_edge": 0.15, "data_quality": ["ok"]},
         "direction": {"sides": ["long", "short"], "hedge": "basket"},
         "sizing": {"max_weight_pct": 2.0, "target_risk_pp": 1.0, "scale": "inverse_sigma"},
         "exit": {"stop_sigma": 1.5, "take_sigma": 2.0, "max_hold_sessions": 5},
         "invalidation": {"on_new_event": True, "data_quality_block": ["stale"], "on_model_not_live": True, "on_drift_alert": True}}  # fmt: skip


def _swap(url: str, name: str) -> str:
    return f"{url.rpartition('/')[0]}/{name}"


@pytest.fixture(scope="session")
def template() -> Iterator[str]:
    admin = os.environ.get("TEST_DATABASE_URL")
    if not admin:
        pytest.skip("TEST_DATABASE_URL not set (Postgres-backed tests)")
    name = f"tr_tmpl_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"create database {name}")
    with psycopg.connect(_swap(admin, name), autocommit=True) as c:
        for f in sorted((ROOT / "supabase/migrations").glob("*.sql")) + sorted(
            (ROOT / "supabase/seed").glob("*.sql")
        ):
            c.execute(f.read_text())
    yield name
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def conn(template: str) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    admin = os.environ["TEST_DATABASE_URL"]
    name = f"tr_t_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"create database {name} template {template}")
    c2 = psycopg.connect(_swap(admin, name), autocommit=True, row_factory=dict_row)
    yield c2
    c2.close()
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f"drop database if exists {name} with (force)")


def sessions(a: date, b: date) -> list[date]:
    out, d = [], a
    while d <= b:
        if is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def price_of(sec: str, d: date) -> float:
    base = {"sec_nvda": 150.0, "sec_amd": 120.0, "sec_soxx": 250.0}[sec]
    return round(base * (1 + 0.001 * (d.toordinal() % 17)), 4)


@pytest.fixture
def research(conn) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    """SYNTHETIC research side: bars, a live model, an approved definition, an entry signal for NVDA on 2026-12-01."""
    rows = []
    for d in sessions(date(2026, 11, 2), date(2026, 12, 31)):
        close = session_close(d)
        for s in SECS:
            rows.append(
                (
                    s,
                    d,
                    1,
                    price_of(s, d),
                    close,
                    0,
                    1,
                    0,
                    "src_fixture_synthetic",
                    close + timedelta(minutes=1),
                    close + timedelta(minutes=15),
                )
            )
    with conn.cursor() as cur, cur.copy("copy daily_bars (security_id, session_date, bar_version, close, official_close_ts, volume, "
                                        "split_ratio, dividend_cash, source_id, received_at, available_at) from stdin") as cp:  # fmt: skip
        for r in rows:
            cp.write_row(r)
    conn.execute("""insert into training_dataset_versions (dataset_version_id, target_id, feature_set_version, label_version, source_versions,
                    time_range, splits, availability_check_passed, n_rows, n_trading_days, n_event_clusters, class_balance, exclusions, manifest_path)
                    values ('ds_t', 'close_5d', 'hz-0.1', 'lbl-h-0.1', '{}', '{}', '[]', true, 0, 0, 0, '{}', '{}', 'x')""")
    conn.execute("""insert into training_runs (training_run_id, dataset_version_id, trigger, code_version, config_hash, random_seed, status,
                    idempotency_key) values ('tr_t', 'ds_t', 'manual', 'x', 'x', 0, 'completed', 'tr_t')""")
    conn.execute("""insert into model_versions (model_version_id, training_run_id, target_id, model_family, param_layers, features, hyperparams,
                    coefficients_path, calibration_version, artifact_sha256, status) values ('mdl_t', 'tr_t', 'close_5d', 'market_logit', 'market',
                    '{}', '{}', 'x', 'none', 'x', 'live')""")
    conn.execute("""insert into model_deployments (deployment_id, target_id, scope, to_model_version_id, approved_by, approval_note, effective_at,
                    state) values ('dep_t', 'close_5d', '{}', 'mdl_t', 'u_rev', 'SYNTHETIC', now(), 'active')""")
    for did, st in (("sigdef_ok", "approved"), ("sigdef_draft", "paper")):
        conn.execute("""insert into signal_definitions (signal_definition_id, name, version, rules, input_targets, input_model_version_ids,
                        cost_model_version, gate_config_version, status, created_by) values (%s, %s, 1, %s, '{close_5d}', '{mdl_t}',
                        'cost-0.1', 'signal-0.1', %s, 'u_res')""", (did, did.removeprefix("sigdef_"), json.dumps(RULES), st))  # fmt: skip
    return {"definition": "sigdef_ok"}


def add_signal(
    conn,
    sid: str,
    sec: str,
    d: date,
    action: str = "enter",
    direction: str = "long",
    size: float = 2.0,  # type: ignore[no-untyped-def]
    definition: str = "sigdef_ok",
    reasons: dict[str, Any] | None = None,
) -> str:
    conn.execute(
        """insert into signals (signal_id, signal_definition_id, security_id, session_date, generated_at, action, direction, size_pct,
               stop_rel_pp, take_rel_pp, max_hold_sessions, prediction_ids, reasons, state, idempotency_key)
           values (%s, %s, %s, %s, %s, %s::signal_action, %s::trade_direction, %s, %s, %s, %s, %s, %s, 'open', %s)""",
        (sid, definition, sec, d, datetime.combine(d, time(17, 30), tzinfo=ET), action, direction, size if action == "enter" else None,
         -4.5 if action == "enter" else None, 6.0 if action == "enter" else None, 5 if action == "enter" else None,
         ["pred_t"] if action == "enter" else [], json.dumps(reasons or {"edge": 0.2}), sid),
    )  # fmt: skip
    return sid


def at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(d, time(hh, mm), tzinfo=ET).astimezone(UTC)
