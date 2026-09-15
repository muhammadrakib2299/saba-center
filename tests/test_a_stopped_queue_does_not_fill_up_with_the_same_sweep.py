"""An outage must cost the time it took, not the time it took times the tick rate.

Measured on the operator's installation the moment §235 brought the worker back. An hour and a
half of `_claim` raising on every pass, and the queue it came back to::

    sync_price_channels   51        seller_health         12
    sync_buyer_history    12        twofa_sweep            7
    possession_sweep       7        release_abandoned_sales 6
    check_proxies          6        ...

**108 pending, of which about 94 were the same fourteen jobs over and over.** Running
`sync_price_channels` fifty-one times in succession asks fifty-one identical questions and
writes the last answer, which is what running it once does.

The cause is a division that is right everywhere else: `tick_scheduler` is called by `loop`
*directly*, not through the claim, so it is deliberately independent of whether any work can
be taken. That is why the heartbeat stayed fresh through the outage. The cost is that it also
kept **producing** through an outage that consumed nothing.

`schedule_due`'s existing guard counts periods — `mark_ran` moves the timestamp, so a *slow*
job is never queued twice. It cannot help here, because these jobs were not slow. They were
never started, and every period genuinely came due.

So the guard now also asks whether the last copy is still sitting in the queue unclaimed. The
one it must not swallow is the slow job the old guard was written for: a `LEASED` copy is
*running*, and the next period is a real second run.
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.server import jobs
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task


def _pending(session, kind: str) -> int:
    return (
        session.scalar(
            select(func.count(Task.id)).where(Task.kind == kind, Task.state == TaskState.PENDING)
        )
        or 0
    )


def test_a_due_job_is_queued_when_nothing_of_its_kind_is_waiting(data_dir) -> None:
    """The ordinary path, unchanged: due and nothing queued means queue it."""
    with session_scope() as session:
        assert "seller_health" in jobs.schedule_due(session)
        assert _pending(session, "seller_health") == 1


def test_a_stopped_worker_does_not_collect_fifty_one_copies_of_one_sweep(data_dir) -> None:
    """The outage, compressed: many ticks, nothing claiming, one copy at the end of it.

    Every period is forced due, which is exactly what an hour and a half of real time did.
    """
    with session_scope() as session:
        for _ in range(60):
            jobs.schedule_due(session)
            # Every period comes round again, and still nothing claims any of it. Clearing the
            # last-run stamps is that hour and a half of wall clock without the wait.
            for job in jobs.JOBS:
                row = session.get(jobs.SettingRow, jobs.last_run_key(job.kind))
                if row is not None:
                    session.delete(row)
            session.flush()

        assert _pending(session, "sync_price_channels") == 1, (
            f"{_pending(session, 'sync_price_channels')} copies of one sweep after 60 ticks"
        )
        total = session.scalar(select(func.count(Task.id)).where(Task.state == TaskState.PENDING))
        assert total <= len(jobs.JOBS), (
            f"{total} pending tasks from {len(jobs.JOBS)} jobs — the backlog compounded again"
        )


def test_a_job_that_is_running_is_still_queued_for_its_next_period(data_dir) -> None:
    """The case the old guard was written for, which this must not swallow.

    A `LEASED` copy is a *running* one. Its next period is a genuine second run — a sweep that
    takes longer than its own interval still owes the interval after it — and skipping that
    would quietly halve the rate of every slow job on the installation.
    """
    with session_scope() as session:
        jobs.schedule_due(session)
        task = session.scalar(select(Task).where(Task.kind == "seller_health"))
        assert task is not None
        task.state = TaskState.LEASED  # the worker picked it up and is running it

        # Its period comes round again while it is still going.
        row = session.get(jobs.SettingRow, jobs.last_run_key("seller_health"))
        if row is not None:
            session.delete(row)
        session.flush()

        assert "seller_health" in jobs.schedule_due(session), (
            "a running sweep blocked its own next period"
        )
        assert _pending(session, "seller_health") == 1


def test_the_period_still_moves_on_when_the_copy_is_skipped(data_dir) -> None:
    """Skipping the enqueue must not mean asking again on the very next tick.

    ``mark_ran`` is called on both branches. Without it the job would read as due for ever,
    and `jobs.scheduled` would be written at the tick rate — trading a queue full of
    duplicates for a log full of them.
    """
    with session_scope() as session:
        jobs.schedule_due(session)
        before = session.get(jobs.SettingRow, jobs.last_run_key("seller_health"))
        assert before is not None

        # Due again, copy still pending and unclaimed.
        session.delete(before)
        session.flush()
        assert "seller_health" not in jobs.schedule_due(session), "it queued a second copy"

        after = session.get(jobs.SettingRow, jobs.last_run_key("seller_health"))
        assert after is not None, "the period was not marked, so it is due again immediately"
        assert _pending(session, "seller_health") == 1
