"""An exclusive task waits for a run; nothing else waits for the exclusive task.

`_fill` drains every lane when an exclusive task is due and anything is in flight — which is
right for a backup under a verify sweep and wrong under a run: a run is hours of conversation,
and `purge_sessions` (then exclusive) was enqueued by settlement on *every* sign-out, so the
first sale of a batch stopped every other lane for the rest of it. The login-code read for an
open hand sale, the settlements, the verifies, the price passes — all pending until the last
number had been offered.

Two halves: `purge_sessions` is ordinary maintenance now (it prunes rows; session files are
kept for ever), and a drain never begins while the sell lane is carrying anything.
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
from app.server.infra.models import Base, Task
from app.server.lanes import EXCLUSIVE_KINDS, lane_of


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_drain_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_purging_sessions_is_maintenance_not_exclusive() -> None:
    assert "purge_sessions" not in EXCLUSIVE_KINDS
    assert lane_of("purge_sessions").name == "maintenance"
    assert "backup" in EXCLUSIVE_KINDS


def _queue(session_factory) -> None:
    with session_factory() as session:
        session.add(Task(kind="backup", payload={}, state=TaskState.PENDING))
        session.add(Task(kind="verify_account", payload={"phone": "1"}, state=TaskState.PENDING))
        session.commit()


def test_a_due_backup_still_drains_the_lanes_when_no_run_is_going(db) -> None:
    _queue(db)
    in_flight = worker._InFlight(
        by_lane={"verify": {"verify_account": 1}}, proxies={}, total=1, ids=frozenset({99})
    )
    assert worker._fill("tester", in_flight) == []


def test_a_due_backup_waits_for_the_run_instead_of_starving_every_lane(db) -> None:
    _queue(db)
    in_flight = worker._InFlight(
        by_lane={"sell": {"sell_run": 1}}, proxies={}, total=1, ids=frozenset({99})
    )
    claimed = worker._fill("tester", in_flight)
    kinds = {task.kind for task in claimed}
    assert "verify_account" in kinds
    assert "backup" not in kinds
