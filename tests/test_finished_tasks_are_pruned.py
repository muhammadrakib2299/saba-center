"""Finished tasks are removed after two weeks; the record is not.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W5**). Nothing removed a task
row once its work was done. The sixty-second price pass alone writes 1,440 a day, every
verify and every sweep writes its own, and the queue's own questions — *what is waiting, what
gave up* — are asked of that table all day.

A finished task is machinery, not evidence: what it did is on the account, in the audit
trail and in the log. So the daily clean-up takes the ones that are over and old. It leaves:

* anything still to run, or running;
* a task that gave up and that nobody has looked at — that is what the bell counts;
* the newest of each kind, so a job can still say when it last worked;
* everything from the last fourteen days.

The audit trail, the buyers' messages, the channel posts and each account's own history are
**not** pruned. They are the record the books rest on, and how long to keep them is the
operator's to decide.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AccountEvent, AuditEvent, Task
from app.server.schema import ensure_schema
from app.server.services import audit, retention

LONG_AGO = timedelta(days=worker.KEEP_FINISHED_TASKS_DAYS + 1)
RECENTLY = timedelta(days=worker.KEEP_FINISHED_TASKS_DAYS - 1)


@pytest.fixture(autouse=True)
def schema():
    ensure_schema()


def _task(kind: str, state: TaskState, *, age: timedelta, seen: bool = False) -> int:
    with session_scope() as session:
        task = Task(
            kind=kind,
            payload={},
            state=state,
            acknowledged_at=utcnow() if seen else None,
        )
        session.add(task)
        session.flush()
        when = utcnow() - age
        # `updated_at` is stamped on every write, so it is set where the ORM does not look.
        session.execute(Task.__table__.update().where(Task.id == task.id).values(updated_at=when))
        return task.id


def _left() -> set[int]:
    with session_scope() as session:
        return set(session.scalars(select(Task.id)))


def test_an_old_finished_task_goes_and_a_recent_one_stays() -> None:
    old = _task("verify_account", TaskState.DONE, age=LONG_AGO)
    recent = _task("verify_account", TaskState.DONE, age=RECENTLY)
    newest = _task("verify_account", TaskState.DONE, age=timedelta(minutes=1))

    assert worker.prune_finished_tasks() == 1

    assert old not in _left()
    assert {recent, newest} <= _left()


def test_work_still_to_do_is_never_touched() -> None:
    waiting = _task("verify_account", TaskState.PENDING, age=LONG_AGO * 10)
    running = _task("import_path", TaskState.LEASED, age=LONG_AGO * 10)

    assert worker.prune_finished_tasks() == 0
    assert {waiting, running} <= _left()


def test_a_task_that_gave_up_stays_until_somebody_has_looked() -> None:
    unseen = _task("verify_account", TaskState.DEAD, age=LONG_AGO * 10)
    seen = _task("verify_account", TaskState.DEAD, age=LONG_AGO, seen=True)
    _task("verify_account", TaskState.DONE, age=timedelta(minutes=1))  # so neither is newest

    worker.prune_finished_tasks()

    assert unseen in _left(), "the bell counts this one"
    assert seen not in _left()


def test_the_newest_of_each_kind_is_kept_however_old() -> None:
    """A weekly job, or one switched off for a month: *when did it last work* is this row."""
    older = _task("cleanup_sold_accounts", TaskState.DONE, age=LONG_AGO * 3)
    last = _task("cleanup_sold_accounts", TaskState.DONE, age=LONG_AGO * 2)

    worker.prune_finished_tasks()

    assert last in _left()
    assert older not in _left()


def test_the_last_one_that_worked_is_kept_behind_a_newer_failure() -> None:
    worked = _task("backup", TaskState.DONE, age=LONG_AGO * 2)
    failed = _task("backup", TaskState.DEAD, age=LONG_AGO, seen=True)

    worker.prune_finished_tasks()

    assert {worked, failed} <= _left()


def test_a_great_many_go_in_small_pieces(monkeypatch) -> None:
    """The first clean-up on a machine a year old is hundreds of thousands of rows. One
    statement would hold the database's one writer for all of them."""
    monkeypatch.setattr(worker, "PRUNE_BATCH", 10)
    for _ in range(35):
        _task("sync_price_channels", TaskState.DONE, age=LONG_AGO)
    _task("sync_price_channels", TaskState.DONE, age=timedelta(minutes=1))

    assert worker.prune_finished_tasks() == 35
    assert len(_left()) == 1


def test_the_daily_clean_up_does_it() -> None:
    old = _task("verify_account", TaskState.DONE, age=LONG_AGO)
    _task("verify_account", TaskState.DONE, age=timedelta(minutes=1))

    report = retention.purge_due()

    assert old not in _left()
    assert report["tasks_pruned"] == 1


def test_the_record_is_not_pruned() -> None:
    """Whatever its age. These are not this job's to remove."""
    with session_scope() as session:
        audit.record(session, action="test.something", entity_type="account", entity_id="1")
        session.flush()
        session.execute(AuditEvent.__table__.update().values(at=utcnow() - timedelta(days=4000)))
    with session_scope() as session:
        before = session.scalar(select(func.count(AuditEvent.id)))

    retention.purge_due()

    with session_scope() as session:
        assert session.scalar(select(func.count(AuditEvent.id))) == before
        assert session.scalar(select(func.count(AccountEvent.id))) == 0


def test_how_big_each_growing_table_is_can_be_read() -> None:
    """`GET /state` → `size`: the rows in each table that grows, and which of them the daily
    clean-up trims — so *is this getting big?* is a request, not a database tool."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app
    from app.server.services import api_keys

    _task("verify_account", TaskState.DONE, age=timedelta(minutes=1))
    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.get(
        "/api/v1/state", headers={"x-requested-with": "tg-sell", "x-api-key": token}
    )

    assert answer.status_code == 200, answer.text
    size = answer.json()["size"]
    assert size["rows"]["tasks"] == 1
    assert {"audit_events", "account_events", "buyer_messages", "buyer_channel_posts"} <= set(
        size["rows"]
    )
    assert size["trimmed_daily"] == ["idempotency_keys", "sync_runs", "tasks"]
    assert size["finished_tasks_kept_days"] == worker.KEEP_FINISHED_TASKS_DAYS
