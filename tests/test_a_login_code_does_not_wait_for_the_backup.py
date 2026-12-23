"""A login code that a buyer is waiting for does not wait for the backup.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W4**). When a backup falls
due while anything is running, the worker *drains*: nothing new is admitted in any lane until
what is running has finished, and then the backup takes the machine. That is right for a
verify sweep and a price pass, which lose nothing by starting a few minutes late. It was
also applied to the lane a person stands over. A login-code read queued one minute into a
twenty-minute import waited for the import and then the backup — and a login code is good
for a few minutes. The buyer had long since given up.

Two kinds are let through a drain: the login-code read and the sale's sign-out, the two a
buyer is on the other end of. Everything else waits as before, and **nothing** runs beside
a backup once it has started — that is what the drain is for.

Since **D264** a drain does not begin under an import at all
(``test_a_backup_waits_for_an_import_and_holds_only_the_next_folder_and_run.py``): a folder
of 40,000 pairs made the wait the better part of an hour. The long task these tests drain
under is therefore a check of exits, the longest thing a drain still waits for.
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
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Task
from app.server.lanes import lane_of


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_drain_w4_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _queued(db, *kinds: str, backup: TaskState = TaskState.PENDING) -> None:
    """A backup that is due, and the work that arrived behind it."""
    with db() as session:
        session.add(
            Task(
                kind="backup",
                payload={},
                state=backup,
                lease_owner="tester" if backup is TaskState.LEASED else None,
                lease_until=utcnow() if backup is TaskState.LEASED else None,
            )
        )
        for number, kind in enumerate(kinds):
            session.add(Task(kind=kind, payload={"phone": str(number)}, state=TaskState.PENDING))
        session.commit()


def _exits_are_being_checked() -> worker._InFlight:
    return worker._InFlight(
        by_lane={lane_of("check_proxies").name: {"check_proxies": 1}},
        proxies={},
        total=1,
        ids=frozenset({99}),
    )


def _admitted(in_flight: worker._InFlight) -> list[str]:
    return sorted(task.kind for task in worker._fill("tester", in_flight))


def test_a_login_code_read_is_admitted_while_the_lanes_drain(db) -> None:
    _queued(db, "read_login_code")

    assert _admitted(_exits_are_being_checked()) == ["read_login_code"]


def test_so_is_the_sign_out_a_sale_is_waiting_for(db) -> None:
    _queued(db, "settle_offer")

    assert _admitted(_exits_are_being_checked()) == ["settle_offer"]


def test_everything_else_still_waits_for_the_backup(db) -> None:
    """Including the rest of the lane a person stands over: a scrub loses nothing by waiting,
    and a hundred of them queued at once would keep the backup out for an hour."""
    _queued(
        db,
        "verify_account",
        "sync_prices",
        "scrub_account",
        "end_other_sessions",
        "reset_cloud_password",
        "sell_run",
        "import_path",
    )

    assert _admitted(_exits_are_being_checked()) == []


def test_only_the_two_get_through_when_they_are_queued_with_the_rest(db) -> None:
    _queued(db, "verify_account", "scrub_account", "read_login_code", "settle_offer")

    assert _admitted(_exits_are_being_checked()) == ["read_login_code", "settle_offer"]


def test_nothing_runs_beside_a_backup_that_has_started(db) -> None:
    """The backup copies the data folder. A code read beside it writes a session file."""
    _queued(db, "read_login_code", "settle_offer", backup=TaskState.LEASED)
    backup_lane = lane_of("backup").name
    the_backup_is_running = worker._InFlight(
        by_lane={backup_lane: {"backup": 1}}, proxies={}, total=1, ids=frozenset({1})
    )

    assert _admitted(the_backup_is_running) == []


def test_the_backup_still_takes_the_machine_when_it_is_quiet(db) -> None:
    _queued(db, "read_login_code")
    nothing_is_running = worker._InFlight(by_lane={}, proxies={}, total=0, ids=frozenset())

    assert _admitted(nothing_is_running) == ["backup"]


def test_they_do_not_get_more_than_their_lane(db) -> None:
    """Let through the drain, not through the lane's own width."""
    _queued(db, "read_login_code", "read_login_code", "read_login_code")
    width = worker.configured_width(lane_of("read_login_code"))
    busy = worker._InFlight(
        by_lane={
            lane_of("check_proxies").name: {"check_proxies": 1},
            lane_of("read_login_code").name: {"read_login_code": width},
        },
        proxies={},
        total=1 + width,
        ids=frozenset({97, 98, 99}),
    )

    assert _admitted(busy) == []
