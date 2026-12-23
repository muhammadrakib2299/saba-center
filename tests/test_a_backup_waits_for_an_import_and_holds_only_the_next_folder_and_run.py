"""A backup waits for the import that is running, and holds only the next folder and the
next run (D264).

A task that needs the machine to itself (the hourly backup) *drains* the lanes: nothing new
is admitted until what is running has ended. Under an import that was every other job held
for the rest of the import — on the owner's PC, 2026-12-23: a backup queued at 03:26 while an
import of more than 2,000 accounts ran, and no other task had run by 03:50, with 14 waiting
(``bugs.md``). A folder of 40,000 pairs is longer still, and a queue of twelve folders is one
import after another all afternoon.

So a drain does not begin under an import, as it never began under a run: the checks, the
prices and the chats go on. What is held is long work alone — the folder being copied ends,
the next folder and the next run wait — and the drain begins then, with nothing long left to
wait for. Under a run that is already going nothing is held at all, the folders included.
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


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_import_drain_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _queue(session_factory, *kinds: str) -> None:
    with session_factory() as session:
        for index, kind in enumerate(kinds):
            payload = {"source_path": f"D:\\in\\{index}"} if kind == "import_path" else {}
            session.add(Task(kind=kind, payload=payload, state=TaskState.PENDING))
        session.commit()


def _importing(count: int = 1) -> worker._InFlight:
    return worker._InFlight(
        by_lane={"import": {"import_path": count}},
        proxies={},
        total=count,
        ids=frozenset(range(900, 900 + count)),
    )


def test_a_due_backup_does_not_hold_the_other_lanes_under_an_import(db) -> None:
    _queue(db, "backup", "verify_account", "sync_prices_all")

    kinds = {task.kind for task in worker._fill("tester", _importing())}

    # The checks and the prices go on while the folder is copied; the backup waits for it.
    assert "verify_account" in kinds
    assert "sync_prices_all" in kinds
    assert "backup" not in kinds


def test_the_next_folder_waits_for_the_backup(db, monkeypatch) -> None:
    # A lane wide enough for a second import, so that only the waiting backup keeps it out.
    monkeypatch.setattr(
        worker, "configured_width", lambda lane: 2 if lane.name == "import" else lane.width
    )
    _queue(db, "import_path", "verify_account")
    without = {task.kind for task in worker._fill("tester", _importing())}
    assert "import_path" in without, "with nothing waiting, the lane takes a second folder"

    _queue(db, "backup", "import_path")
    kinds = {task.kind for task in worker._fill("tester", _importing())}

    assert "import_path" not in kinds
    assert "backup" not in kinds


def test_under_an_import_a_run_begins_when_no_backup_is_waiting(db) -> None:
    _queue(db, "sell_run")

    assert "sell_run" in {task.kind for task in worker._fill("tester", _importing())}


def test_a_run_asked_for_while_the_backup_waits_for_a_folder_waits_too(db) -> None:
    """The backup must have the machine when the folder ends. A run begun in that wait is
    hours of conversation the backup then waits for as well, and a folder that ends under a
    run lets the next folder in: the backup lost its turn at every folder that ended under a
    run (found in review, 2026-12-23). So the wait holds the next run as it holds the next
    folder, and still nothing else."""
    _queue(db, "backup", "sell_run", "watch_hand_sale", "verify_account")

    kinds = {task.kind for task in worker._fill("tester", _importing())}

    assert "sell_run" not in kinds
    assert "watch_hand_sale" not in kinds
    assert "verify_account" in kinds
    assert "backup" not in kinds


def test_under_a_run_the_folders_go_on_and_the_backup_waits_for_the_run(db) -> None:
    """Never under a run (2026-11-01 review, §5.1), and that holds for the next folder too: a
    backup falls due every hour and a run lasts several, so a hold begun under a run would
    keep every folder out for the rest of it."""
    _queue(db, "backup", "import_path", "verify_account")
    selling = worker._InFlight(
        by_lane={"sell": {"sell_run": 1}}, proxies={}, total=1, ids=frozenset({77})
    )

    kinds = {task.kind for task in worker._fill("tester", selling)}

    assert "import_path" in kinds
    assert "verify_account" in kinds
    assert "backup" not in kinds


def test_once_the_import_has_ended_the_lanes_drain_as_they_always_did(db) -> None:
    _queue(db, "backup", "import_path", "verify_account")
    checking = worker._InFlight(
        by_lane={"verify": {"verify_account": 1}}, proxies={}, total=1, ids=frozenset({99})
    )

    # Nothing new while the last check ends: not the next folder, not another check.
    assert worker._fill("tester", checking) == []


def test_with_the_machine_quiet_the_backup_goes_before_the_next_folder(db) -> None:
    _queue(db, "import_path", "backup")
    quiet = worker._InFlight(by_lane={}, proxies={}, total=0, ids=frozenset())

    assert [task.kind for task in worker._fill("tester", quiet)] == ["backup"]
