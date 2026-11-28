"""Runbook drill (DP 2.14; runbooks source-outage, settlement-backlog, worker-crash; AC-36, AC-18; OQ-65).

Four scenarios on SYNTHETIC data against a scratch database, each following its runbook and recording what the
system did on its own and what the operator step changed:
1. evidence source outage: warning at 5 min, critical at 15 min, acknowledged, closed on recovery;
2. market feed stale: a 6-minute gap gives stale snapshots and a quote_stale alert that closes after the feed returns;
3. settlement backlog: overdue settle_due jobs raise the alert; draining the queue closes it;
4. worker crash: a job held by a dead worker is reclaimed after the 5-minute lock timeout and completed.
"""

from __future__ import annotations

import time as _time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

import pandas as pd

from sr.calendar.calendar import ET, et_to_utc
from sr.db import Conn
from sr.evidence.live import LivePoller
from sr.evidence.sources.base import RawDocument
from sr.jobs.queue import claim, enqueue
from sr.jobs.worker import Worker
from sr.ops.health import PollerHealth, check_backlog, check_sources
from sr.ops.notify import LogNotifier


@dataclass
class Scenario:
    name: str
    runbook: str
    steps: list[str] = field(default_factory=list)
    passed: bool = False
    wall_s: float = 0.0


def _open(conn: Conn, ref: str) -> list[str]:
    return [
        f"{r['kind']}/{r['severity']}"
        for r in conn.execute(
            "select kind, severity from alerts where ref = %s and resolved_at is null order by opened_at",
            (ref,),
        )
    ]


class _Clock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


class _Source:
    source_id = "src_company_ir"

    def __init__(self) -> None:
        self.down = False

    def poll(self, since_utc: datetime) -> list[RawDocument]:
        if self.down:
            raise ConnectionError("source unreachable (drill)")
        return []


def outage(conn: Conn, t0: datetime) -> Scenario:
    sc = Scenario("证据源中断 16 分钟", "source-outage.md")
    clock, src = _Clock(t0), _Source()
    poller = LivePoller(conn, [src], clock)
    h, log = PollerHealth(t0), LogNotifier()

    def tick() -> str:
        h.record(poller.poll_due())
        return str(check_sources(conn, h.signals(poller, clock.t), clock.t, log)[0]["status"])

    tick()
    src.down = True
    sc.steps.append("T+0 来源停止响应（合成）")
    marks = {}
    for m in range(1, 17):
        clock.t = t0 + timedelta(minutes=m)
        st = tick()
        if m in (4, 5, 15):
            marks[m] = (st, _open(conn, "src_company_ir"))
            sc.steps.append(f"T+{m} 分钟：状态 {st}，未关闭告警 {marks[m][1] or '无'}")
    aid = conn.execute(
        "select alert_id from alerts where ref = 'src_company_ir' and severity = 'critical'"
    ).fetchone()
    conn.execute(
        "update alerts set acknowledged_by = 'drill-operator', acknowledged_at = %s where alert_id = %s",
        (clock.t, aid["alert_id"] if aid else None),
    )
    sc.steps.append("值班确认 critical 告警（记录确认人与时间）")
    src.down = False
    clock.t = t0 + timedelta(minutes=20)
    st = tick()
    left = _open(conn, "src_company_ir")
    sc.steps.append(
        f"T+20 来源恢复：状态 {st}，未关闭告警 {left or '无'}；通知 {[a.severity for a in log.sent]}"
    )
    sc.passed = (
        marks[4][1] == []
        and marks[5][1] == ["source_down/warning"]
        and marks[15][1] == ["source_down/warning", "source_down/critical"]
        and left == []
    )
    return sc


def stale_quotes(conn: Conn, raw: pd.DataFrame, closes: dict[str, float | None]) -> Scenario:
    from sr.jobs.live_day import run_live_day
    from sr.marketdata.live import Outage, SimulatedFeed

    sc = Scenario("行情中断 6 分钟", "source-outage.md（行情部分）")
    d = date(2026, 12, 1)
    o0, o1 = et_to_utc(d, time(9, 58)), et_to_utc(d, time(10, 4))
    symbols = dict(raw[["symbol", "security_id"]].drop_duplicates().itertuples(index=False, name=None))
    feed = SimulatedFeed(raw, symbols, [Outage(o0, o1)])
    sc.steps.append("09:58–10:04 ET 行情源无报价（合成 fixture）")
    run_live_day(
        conn,
        feed,
        symbols,
        d,
        ["sec_nvda"],
        closes,
        scan_every_s=600,
        until=et_to_utc(d, time(10, 12)),
        poller_sources=[_Source()],  # a quiet evidence source, so collection runs exist (snapshots can be ok)
    )
    q = {
        r["t"]: r["data_quality"]
        for r in conn.execute(
            """select to_char(analysis_as_of at time zone 'America/New_York', 'HH24:MI') as t, data_quality
                 from security_state_snapshots where security_id = 'sec_nvda' and trigger_type = 'scheduled'"""
        )
    }
    al = conn.execute(
        "select severity, opened_at, resolved_at from alerts where kind = 'quote_stale' order by opened_at"
    ).fetchall()
    sc.steps.append(f"快照质量：10:00 {q.get('10:00')}、10:05 {q.get('10:05')}、10:10 {q.get('10:10')}")
    sc.steps.append(
        "quote_stale 告警："
        + "; ".join(
            f"{a['severity']} {a['opened_at'].astimezone(ET):%H:%M} ET → 关闭 {a['resolved_at'].astimezone(ET):%H:%M} ET"
            if a["resolved_at"]
            else f"{a['severity']} 未关闭"
            for a in al
        )
    )
    sc.passed = (
        q.get("10:00") == "stale"
        and q.get("10:10") == "ok"
        and bool(al)
        and all(a["resolved_at"] for a in al)
    )
    return sc


def backlog(conn: Conn, t0: datetime) -> Scenario:
    sc = Scenario("结算积压", "settlement-backlog.md")
    for i in range(3):
        enqueue(conn, "settle_due", {"prediction_id": f"pred_drill_{i}"}, f"drill|settle|{i}", t0)
    sc.steps.append("3 个 settle_due 任务到期但 worker 未运行")
    n1 = check_backlog(conn, t0 + timedelta(minutes=11))
    sc.steps.append(f"T+11 分钟：逾期 {n1}，告警 {_open(conn, 'settle_due')}")
    w = Worker(
        conn,
        {"settle_due": lambda c, j, now: None},
        clock=lambda: t0 + timedelta(minutes=12),
        worker_id="drill",
    )
    done = w.drain()
    sc.steps.append(f"按手册运行 worker：处理 {len(done)} 个任务（演练用空处理器）")
    n2 = check_backlog(conn, t0 + timedelta(minutes=13))
    sc.steps.append(f"T+13 分钟：逾期 {n2}，告警 {_open(conn, 'settle_due') or '已关闭'}")
    sc.passed = n1 == 3 and n2 == 0 and _open(conn, "settle_due") == []
    return sc


def worker_crash(conn: Conn, t0: datetime) -> Scenario:
    sc = Scenario("worker 崩溃", "worker-crash.md")
    jid, _ = enqueue(
        conn, "source_healthcheck", {"drill": True}, "drill|crash", t0
    )  # a type nothing else queues
    claim(conn, "crashed-worker", t0, ["source_healthcheck"])
    sc.steps.append("worker A 领取任务后崩溃（锁未释放）")
    w = Worker(
        conn,
        {"source_healthcheck": lambda c, j, now: None},
        clock=lambda: t0 + timedelta(minutes=4),
        worker_id="B",
    )
    early = w.drain()
    sc.steps.append(f"T+4 分钟：worker B 领取 {len(early)} 个（锁未超时）")
    w.clock = lambda: t0 + timedelta(minutes=6)
    late = w.drain()
    j = conn.execute("select status, attempts, last_error from jobs where job_id = %s", (jid,)).fetchone()
    assert j is not None
    sc.steps.append(
        f"T+6 分钟：锁超时回收，worker B 完成：状态 {j['status']}，尝试 {j['attempts']} 次（{j['last_error']}）"
    )
    sc.passed = not early and len(late) == 1 and j["status"] == "succeeded" and j["attempts"] == 2
    return sc


def run_all(
    conn: Conn, raw: pd.DataFrame | None = None, closes: dict[str, float | None] | None = None
) -> list[Scenario]:
    t0 = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    out = []
    steps: list[Callable[[], Scenario]] = [
        lambda: outage(conn, t0),
        lambda: backlog(conn, t0),
        lambda: worker_crash(conn, t0),
    ]
    if raw is not None and closes is not None:
        steps.insert(1, lambda: stale_quotes(conn, raw, closes))
    for fn in steps:
        s0 = _time.monotonic()
        sc = fn()
        sc.wall_s = round(_time.monotonic() - s0, 2)
        out.append(sc)
    return out


def to_markdown(scs: list[Scenario], when: str) -> str:
    lines = [
        f"# 运维演练记录 {when}",
        "",
        "合成数据（虚构）、临时数据库；用 `uv run python scripts/drill.py` 重跑。时间是模拟时钟，耗时是本机实际运行时间。",
        "",
        "| 场景 | 手册 | 结果 | 耗时 |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {s.name} | {s.runbook} | {'✅ 通过' if s.passed else '❌ 未通过'} | {s.wall_s}s |" for s in scs
    ]
    for s in scs:
        lines += ["", f"## {s.name}", "", *[f"- {x}" for x in s.steps]]
    return "\n".join(lines) + "\n"


def summary(scs: list[Scenario]) -> dict[str, bool]:
    return {s.name: s.passed for s in scs}
