"""What the work did: how long tasks took, and whether anything is wrong right now.

Review **W6**, 2026-11-11 — *things nobody can see today*. Two reads and no writes:

* :func:`task_timing` — per kind over the last day, how many ran, how long they took and the
  longest any waited to start. It rests on ``tasks.started_at`` and ``tasks.finished_at``,
  which the worker writes; before those, a task row said when it was queued and when it was
  last touched, and a heartbeat touches it every few seconds.
* :func:`health_problems` — the sentences behind ``/health``'s ``status``. That field was the
  constant ``"ok"``. It is ``"degraded"`` now when one of these is true, and the route still
  answers 200: the launchers read the HTTP answer to know the server is *up*, which it is.

Kept apart from the route so each rule can be pinned without a server.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..infra.db import utcnow
from ..infra.models import Task

#: Under this much free space on the data disk, a backup may not fit and SQLite may refuse
#: the next write. Half a gigabyte: low enough not to cry wolf on a small laptop.
LOW_DISK_BYTES = 500 * 1024**2


def _seconds(later, earlier):
    """Seconds between two stored moments, in SQL. ``julianday`` reads the ISO form every
    timestamp in this database is written in, ``Z`` and all."""
    return (func.julianday(later) - func.julianday(earlier)) * 86400.0


def task_timing(session: Session, *, hours: int = 24) -> list[dict]:
    """Per kind, for tries that ended in the last ``hours``: slowest first.

    A try, not a task: a task that failed twice and then worked is three rows' worth of time
    in one row, and its ``started_at`` is the last try's. So ``longest_wait_seconds`` — from
    queued to the start of the last try — includes the earlier tries and their back-off, which
    is what a person waiting for it also waited.
    """
    since = utcnow() - timedelta(hours=hours)
    ran = _seconds(Task.finished_at, Task.started_at)
    waited = _seconds(Task.started_at, Task.created_at)
    rows = session.execute(
        select(Task.kind, func.count(Task.id), func.avg(ran), func.max(ran), func.max(waited))
        .where(
            Task.started_at.is_not(None),
            Task.finished_at.is_not(None),
            Task.finished_at >= since,
        )
        .group_by(Task.kind)
        .order_by(func.max(ran).desc())
    ).all()
    return [
        {
            "kind": kind,
            "runs": int(runs),
            "average_seconds": round(float(average or 0), 1),
            "longest_seconds": round(float(longest or 0), 1),
            "longest_wait_seconds": round(max(0.0, float(longest_wait or 0)), 1),
        }
        for kind, runs, average, longest, longest_wait in rows
    ]


#: The tables that grow with use, and the three a daily job trims. The rest are the record the
#: books rest on — the audit trail, the buyers' own messages and posts, each account's
#: history, what every price was — and are kept until the operator decides otherwise.
TRIMMED_DAILY = ("idempotency_keys", "sync_runs", "tasks")


def table_rows(session: Session) -> dict[str, int]:
    """How many rows each growing table holds (review **W5**). A count per table, so this is
    for ``GET /state`` — asked when somebody wants to know — and never for anything polled."""
    from ..infra.models import (
        AccountEvent,
        AuditEvent,
        BuyerBalanceRow,
        BuyerChannelPost,
        BuyerMessage,
        BuyerPriceHistory,
        IdempotencyKey,
        PriceAlert,
        SyncRun,
    )

    tables = (
        AccountEvent,
        AuditEvent,
        BuyerBalanceRow,
        BuyerChannelPost,
        BuyerMessage,
        BuyerPriceHistory,
        IdempotencyKey,
        PriceAlert,
        SyncRun,
        Task,
    )
    return {
        model.__tablename__: int(session.scalar(select(func.count()).select_from(model)) or 0)
        for model in sorted(tables, key=lambda model: model.__tablename__)
    }


def health_problems(
    *,
    worker_expected: bool,
    worker_running: bool,
    stall_reason: str,
    disk_free_bytes: int,
    failing_jobs: list[str],
) -> list[str]:
    """What is wrong with this installation right now, one sentence each. Empty is healthy.

    Only things that are true or false, and that a person can do something about:

    * the worker is meant to be running and is not taking work;
    * the data disk is nearly full (``0`` is *could not be measured*, and says nothing);
    * a scheduled job's last run gave up and nobody has looked at it.

    Deliberately **not** here: a locked vault (that is how the app starts), safe mode (a
    switch somebody set), dead tasks in general (the bell counts those).
    """
    problems: list[str] = []
    if worker_expected and not worker_running:
        why = stall_reason.strip() or "it is not running"
        problems.append(f"The worker is not taking work: {why}")
    if 0 < disk_free_bytes < LOW_DISK_BYTES:
        problems.append(
            f"The data disk has {disk_free_bytes // 1024**2} MB free. A backup may not fit, "
            "and the database may refuse the next write."
        )
    if failing_jobs:
        names = ", ".join(sorted(failing_jobs)[:5])
        more = f" and {len(failing_jobs) - 5} more" if len(failing_jobs) > 5 else ""
        problems.append(
            f"Scheduled work failed its last run: {names}{more}. "
            "Settings → Scheduled work shows the reason."
        )
    return problems
