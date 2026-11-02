"""An expired lease on a task that has spent its last attempt is a dead task, not a fresh one.

`claim_one` re-leased any expired LEASED row with ``attempts += 1`` and never looked at
``max_attempts``, so a task whose handler took the process down came back on every restart —
attempts 4/3, 5/3, … — never dead, never triaged, never in the bell. And startup gave back only
the leases that had *expired*, waiting out up to five minutes on the rest although the PID lock
had already proved that nothing could be holding them.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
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
