"""One job that cannot be scheduled is that job's failure, not every job's.

`schedule_due` ran every due job and the heartbeat in one transaction, so one job whose switch
raised, or whose enqueue raised, rolled back all of them — every tick, for ever, with a frozen
heartbeat as the only evidence, and the tick's own exception swallowed by
``contextlib.suppress``. Each job now runs in its own savepoint and is logged by name.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server import jobs, worker
from app.server.infra.models import Base


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_scheduler_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_a_job_whose_enqueue_raises_does_not_take_the_others_with_it(db, monkeypatch) -> None:
    with db() as session:
        due_kinds = [job.kind for job in jobs.due(session)]
    assert len(due_kinds) >= 2, "a fresh database has every enabled job due"
    poisoned = due_kinds[0]
    real_enqueue = worker.enqueue

    def enqueue(session, kind, payload, **kwargs):
        if kind == poisoned:
            raise RuntimeError("the queue refused this one")
        return real_enqueue(session, kind, payload, **kwargs)

    monkeypatch.setattr(worker, "enqueue", enqueue)
    with db() as session:
        scheduled = jobs.schedule_due(session)
        session.commit()

    assert poisoned not in scheduled
    assert set(scheduled) == set(due_kinds) - {poisoned}
    with db() as session:
        # Not marked as run: the failed job is asked again next tick, the others are not.
        assert jobs.get_last_run(session, poisoned) is None
        assert all(jobs.get_last_run(session, kind) is not None for kind in scheduled)


def test_a_job_whose_switch_raises_is_skipped_not_fatal(db, monkeypatch) -> None:
    with db() as session:
        due_kinds = [job.kind for job in jobs.due(session)]
    poisoned = due_kinds[0]
    real_enabled = jobs.enabled

    def enabled(kind: str) -> bool:
        if kind == poisoned:
            raise ValueError("an override that is neither true nor false")
        return real_enabled(kind)

    monkeypatch.setattr(jobs, "enabled", enabled)
    with db() as session:
        still_due = [job.kind for job in jobs.due(session)]
    assert poisoned not in still_due
    assert set(still_due) == set(due_kinds) - {poisoned}
