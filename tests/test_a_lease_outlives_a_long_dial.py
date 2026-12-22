"""A lease lasts as long as the work it guards.

The task lease was a fixed five minutes set once at claim and never renewed; the account lease
a scrub takes was a fixed two. `claim_one`'s own docstring records a nine-minute scrub. Past
the expiry the number left `busy_accounts`, and an operator's *Verify now*, a login-code read or
a run's pre-flight for it could be claimed and open the same session file mid-clear —
*"database is locked"* at best, a corrupt session at worst (**I6**). Now the running task renews
both leases on a heartbeat, so a lease expires only when the process holding it is gone.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Base, Task


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_heartbeat_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def test_a_running_task_renews_its_own_lease_and_its_accounts(db, monkeypatch) -> None:
    now = utcnow()
    with db() as session:
        account = Account(
            phone="5215550000001",
            vault_path="accounts/5215550000001",
            lease_owner="scrub 1",
            lease_until=now + timedelta(seconds=2),
        )
        session.add(account)
        session.flush()
        task = Task(
            kind="probe_long_dial",
            payload={},
            state=TaskState.LEASED,
            lease_owner="w1",
            lease_until=now + timedelta(seconds=1),
            attempts=1,
            account_id=account.id,
        )
        session.add(task)
        session.commit()
        task_id, account_id = task.id, account.id

    seen: list = []

    def handler(_payload: dict) -> dict:
        # A dial that lasts until the lease has moved. A fixed 0.3 s was too short for the
        # heartbeat's thread on a busy PC (`bugs.md`, 2026-12-23).
        until = time.monotonic() + 15
        while not seen or (seen[-1] <= now + timedelta(seconds=60) and time.monotonic() < until):
            time.sleep(0.05)
            with session_scope() as session:
                seen.append(session.get(Task, task_id).lease_until)
        return {"ok": True}

    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setitem(worker._handlers, "probe_long_dial", handler)

    worker._execute(task_id, "probe_long_dial", {}, 1, 3, "verify", account_id, None)

    # Mid-run the task lease had moved well past the second it was claimed with...
    assert seen and seen[-1] > now + timedelta(seconds=60)
    with db() as session:
        done = session.get(Task, task_id)
        assert done.state is TaskState.DONE
        assert done.lease_until is None
        # ...and the account's lease, held by the dial, moved with it rather than lapsing at
        # two seconds while the dial was still on the file.
        account = session.get(Account, account_id)
        assert account.lease_owner == "scrub 1"
        assert account.lease_until > now + timedelta(seconds=60)


def test_a_finished_or_cancelled_task_is_not_renewed(db) -> None:
    with db() as session:
        task = Task(kind="probe", payload={}, state=TaskState.DEAD, last_error="cancelled")
        session.add(task)
        session.commit()
        task_id = task.id
    assert worker.extend_leases(task_id, None) is False
    with db() as session:
        assert session.get(Task, task_id).lease_until is None
