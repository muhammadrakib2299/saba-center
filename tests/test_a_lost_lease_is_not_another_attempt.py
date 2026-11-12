"""An expired lease on a task that has spent its last attempt is a dead task, not a fresh one.

`claim_one` re-leased any expired LEASED row with ``attempts += 1`` and never looked at
``max_attempts``, so a task whose handler took the process down came back on every restart —
attempts 4/3, 5/3, … — never dead, never triaged, never in the bell. And startup gave back only
the leases that had *expired*, waiting out up to five minutes on the rest although the PID lock
had already proved that nothing could be holding them.

**The second of those fixes undid the first** (review **W2**, 2026-11-11). Startup now gives
back *every* lease, and gave it back as ``pending`` without reading ``attempts`` — so by the
time ``claim_one`` looked, there was no leased row left for its rule to see, and the task that
takes the app down was handed out again at every start. The rule is startup's too now.

And a stop is told from a crash, because they look the same from the next start: closing the
app while an import runs leaves the same leased row a crash does. A stop the app was *asked*
for leaves a mark, and the attempt it interrupted is given back — a queue is not an attempt, a
wait is not an attempt, and neither is being closed.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Task


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_lost_lease_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_the_last_attempt_lost_with_its_process_is_dead_not_reclaimed(db) -> None:
    with db() as session:
        task = Task(
            kind="verify_account",
            payload={"phone": "1"},
            state=TaskState.LEASED,
            lease_owner="the process that died",
            lease_until=utcnow() - timedelta(seconds=1),
            attempts=3,
            max_attempts=3,
        )
        session.add(task)
        session.commit()
        task_id = task.id

    with db() as session:
        assert worker.claim_one(session, "w2") is None
        session.commit()
    with db() as session:
        row = session.get(Task, task_id)
        assert row.state is TaskState.DEAD
        assert row.attempts == 3
        assert "lease expired" in (row.last_error or "")


def test_an_expired_lease_with_attempts_left_is_claimed_once_more(db) -> None:
    with db() as session:
        task = Task(
            kind="verify_account",
            payload={"phone": "1"},
            state=TaskState.LEASED,
            lease_owner="the process that died",
            lease_until=utcnow() - timedelta(seconds=1),
            attempts=1,
            max_attempts=3,
        )
        session.add(task)
        session.commit()
        task_id = task.id
    with db() as session:
        claimed = worker.claim_one(session, "w2")
        assert claimed is not None and claimed.id == task_id
        assert claimed.lease_owner == "w2"
        assert claimed.attempts == 2
        assert claimed.state is TaskState.LEASED


def test_startup_gives_every_lease_back_whatever_its_expiry_says(db) -> None:
    with db() as session:
        session.add(
            Task(
                kind="import_path",
                payload={},
                state=TaskState.LEASED,
                lease_owner="the process that died",
                lease_until=utcnow() + timedelta(minutes=4),
                attempts=1,
            )
        )
        session.commit()
    assert worker.recover_stale_leases() == 1
    with db() as session:
        row = session.scalar(__import__("sqlalchemy").select(Task))
        assert row.state is TaskState.PENDING
        assert row.lease_owner is None and row.lease_until is None


# ----------------------------------------------------------------- across a restart (W2)


def _queued(db, kind: str = "verify_account") -> int:
    with db() as session:
        task = worker.enqueue(session, kind, {"phone": "1"})
        session.commit()
        return task.id


def _claim(db, owner: str) -> int | None:
    with db() as session:
        task = worker.claim_one(session, owner)
        session.commit()
        return task.id if task is not None else None


def _row(db, task_id: int) -> Task:
    with db() as session:
        row = session.get(Task, task_id)
        session.expunge(row)
        return row


def test_a_restart_does_not_give_a_spent_task_another_go(db) -> None:
    """What ``claim_one`` has said since 2026-11-01, said where the leased row is now found."""
    with db() as session:
        task = Task(
            kind="verify_account",
            payload={"phone": "1"},
            state=TaskState.LEASED,
            lease_owner="the process that died",
            lease_until=utcnow() + timedelta(minutes=4),
            attempts=3,
            max_attempts=3,
        )
        session.add(task)
        session.commit()
        task_id = task.id

    worker.recover_stale_leases()

    row = _row(db, task_id)
    assert row.state is TaskState.DEAD, "its last attempt was lost, and it was queued again"
    assert row.attempts == 3
    assert row.lease_owner is None and row.lease_until is None
    # Nobody decided this, so it is news: it stays unacknowledged, which is what the bell counts.
    assert row.acknowledged_at is None
    assert _claim(db, "the next process") is None


def test_a_task_that_takes_the_app_down_is_dead_at_the_third_start(db) -> None:
    """The review's sentence, end to end: handed out, the process dies inside it, the app is
    started again — and again, and again, for ever."""
    task_id = _queued(db)

    for start in (1, 2, 3):
        assert _claim(db, f"process {start}") == task_id, f"start {start}: not handed out"
        # …and the process dies in the handler. Nothing is written; the lease stands.
        worker.recover_stale_leases()

    row = _row(db, task_id)
    assert row.state is TaskState.DEAD, f"handed out a fourth time, at attempts {row.attempts}"
    assert row.attempts == 3
    assert _claim(db, "process 4") is None


def test_the_dead_task_says_what_happened_to_it(db) -> None:
    """It reaches the bell as a dead task, and the sentence is all a person has to go on."""
    task_id = _queued(db, "import_path")
    for start in (1, 2, 3):
        _claim(db, f"process {start}")
        worker.recover_stale_leases()

    said = _row(db, task_id).last_error or ""

    assert "the app stopped" in said.lower()
    assert "3 of 3" in said, "it does not say which try it was"
    assert "try it again" in said, "it does not say what to do if it was only a power cut"


def test_a_stop_the_app_was_asked_for_is_not_an_attempt(db) -> None:
    """Closing the app while an import runs is not the import failing. Five ordinary stops,
    more than there are attempts, and the import is still there to carry on."""
    task_id = _queued(db, "import_path")

    for start in range(1, 6):
        assert _claim(db, f"process {start}") == task_id, f"start {start}: it had given up"
        worker.note_stop_asked()
        worker.recover_stale_leases()

    row = _row(db, task_id)
    assert row.state is TaskState.PENDING
    assert row.attempts == 0, "a stop was counted as an attempt"


def test_the_mark_speaks_for_one_stop_only(db) -> None:
    """A stop that was asked for, and then a crash: the second is still an attempt."""
    task_id = _queued(db)
    _claim(db, "process 1")
    worker.note_stop_asked()
    worker.recover_stale_leases()
    assert _row(db, task_id).attempts == 0

    _claim(db, "process 2")
    worker.recover_stale_leases()  # no mark this time: nobody asked

    row = _row(db, task_id)
    assert row.state is TaskState.PENDING
    assert row.attempts == 1, "the crash was forgiven on the strength of an old mark"


def test_a_start_with_nothing_leased_still_uses_the_mark_up(db) -> None:
    """Or a mark left by a quiet stop would forgive the crash after it."""
    worker.note_stop_asked()
    worker.recover_stale_leases()

    task_id = _queued(db)
    _claim(db, "process 2")
    worker.recover_stale_leases()

    assert _row(db, task_id).attempts == 1


def test_the_worker_leaves_the_mark_when_it_is_asked_to_stop(db) -> None:
    """`Stop TG Sell`, Ctrl+C in the window, a restart from the app: each of them sets the
    loop's stop event, and the loop is the one place that knows it was asked."""
    task_id = _queued(db)
    _claim(db, "this process")

    async def asked_to_stop() -> None:
        stop = asyncio.Event()
        stop.set()
        await worker.loop(stop)

    asyncio.run(asked_to_stop())
    worker.recover_stale_leases()

    assert _row(db, task_id).attempts == 0


def test_the_desktop_app_leaves_the_same_mark_before_it_ends_the_server() -> None:
    """The installed app ends the server process outright when its window closes — on Windows
    that is not a signal the server can hear, so the loop above never runs. The wrapper knows
    the close was asked for, and says so in the same file, before it ends the process."""
    wrapper = (Path(worker.__file__).parents[2] / "desktop" / "main.cjs").read_text("utf-8")

    assert worker.STOP_ASKED_FILE in wrapper, "the wrapper and the worker name different files"
    quit_handler = wrapper[wrapper.index('app.on("before-quit"') :]
    assert quit_handler.index(worker.STOP_ASKED_FILE) < quit_handler.index("backend.kill()")


def test_what_startup_reports_is_what_it_gave_back(db) -> None:
    """The start-up line counts leases collected, dead or queued again, as it always has."""
    for attempts in (1, 3):
        with db() as session:
            session.add(
                Task(
                    kind="verify_account",
                    payload={"phone": str(attempts)},
                    state=TaskState.LEASED,
                    lease_owner="the process that died",
                    lease_until=utcnow() + timedelta(minutes=4),
                    attempts=attempts,
                    max_attempts=3,
                )
            )
            session.commit()

    assert worker.recover_stale_leases() == 2
    with db() as session:
        states = sorted(str(task.state) for task in session.scalars(select(Task)))
    assert states == sorted([str(TaskState.DEAD), str(TaskState.PENDING)])
