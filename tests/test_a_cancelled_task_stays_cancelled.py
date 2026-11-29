"""Cancelling a running task marks it dead; finishing must not rewrite that as a success.

`cancel_task` marks a LEASED import or scan DEAD while its thread is still running — the
thread cannot be stopped. When the handler then returned, `_execute` wrote DONE over the
operator's decision, so a cancelled import read as finished.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Base, Task


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_cancel_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_the_operators_cancel_outlives_the_handlers_return(db, monkeypatch) -> None:
    with db() as session:
        task = Task(kind="probe_cancel", payload={}, state=TaskState.LEASED, lease_owner="w1")
        session.add(task)
        session.commit()
        task_id = task.id

    def handler(_payload: dict) -> dict:
        # The operator presses Cancel while this runs.
        with session_scope() as session:
            running = session.get(Task, task_id)
            running.state = TaskState.DEAD
            running.last_error = "cancelled by operator"
        return {"did": "the work anyway"}

    monkeypatch.setitem(worker._handlers, "probe_cancel", handler)
    worker._execute(task_id, "probe_cancel", {}, 1, 3, "import", None, None)

    with db() as session:
        row = session.get(Task, task_id)
        assert row.state is TaskState.DEAD
        assert row.last_error == "cancelled by operator"
        assert row.result is None
