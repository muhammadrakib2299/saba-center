"""An import that is run again carries on with its own run instead of opening another.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I3**). Every attempt at an
import opened a new run. So when a task ran twice — a power cut, or the vault locked under
it — the pairs the first attempt had copied were *duplicates* to the second, and three things
followed:

* the first run never wrote its ending, and read **running** for ever;
* the second run's report said most of the delivery was already held;
* and the health scan, which is queued per run, covered the second run's accounts only. The
  ones the first attempt created sat **unverified with nothing queued** — in stock, unproved,
  and outside the scan the page said had covered the delivery.

One task, one run: an attempt that finds the run its task was already writing goes on with
it, and does not read again what that run has an answer for.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.server import worker
from app.server.domain.errors import LockedError
from app.server.domain.states import ImportItemOutcome, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import importing

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
PHONES = [f"199988877{70 + i}" for i in range(5)]


class _PowerCut(BaseException):
    """The process dying mid-copy. Not an `Exception`, so nothing files the attempt."""


def _forge_pair(folder: Path, phone: str) -> None:
    """A session file the importer can read: the one table and the one row it looks for."""
    con = sqlite3.connect(folder / f"{phone}.session")
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute(
        "INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)",
        (bytes(range(256)),),
    )
    con.commit()
    con.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR}))


@pytest.fixture
def delivery(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    folder = tmp_path / "delivery"
    folder.mkdir()
    for phone in PHONES:
        _forge_pair(folder, phone)
    yield folder
    secret_box.lock()


def _queue(folder: Path, *, verify: bool = True) -> int:
    with session_scope() as session:
        return worker.enqueue(
            session,
            "import_path",
            {"source_path": str(folder), "verify_after": verify, "check_proxies": False},
        ).id


def _breaks_at_the_third_pair(monkeypatch, error: BaseException) -> None:
    """Two pairs are copied; the attempt ends while the third is being read."""
    real = importing.Importer._process
    seen: list[str] = []

    def process(self, session, import_id, candidate):
        seen.append(candidate.stem)
        if len(seen) == 3:
            raise error
        return real(self, session, import_id, candidate)

    monkeypatch.setattr(importing.Importer, "_process", process)


def _runs() -> list[ImportRun]:
    with session_scope() as session:
        rows = list(session.scalars(select(ImportRun).order_by(ImportRun.id)))
        for row in rows:
            session.expunge(row)
        return rows


def _a_power_cut_then_the_next_start(delivery, monkeypatch) -> int:
    task_id = _queue(delivery)
    _breaks_at_the_third_pair(monkeypatch, _PowerCut())
    with pytest.raises(_PowerCut):
        worker.run_once("the process that died")
    monkeypatch.undo()
    # The next start: the lease the dead process left is given back, and the task runs again.
    worker.recover_stale_leases()
    assert worker.run_once("the next process") is True
    return task_id


def test_after_a_power_cut_the_delivery_is_still_one_import(delivery, monkeypatch):
    _a_power_cut_then_the_next_start(delivery, monkeypatch)

    runs = _runs()
    assert len(runs) == 1, f"{len(runs)} imports for one delivery"
    run = runs[0]
    assert run.status == "completed", "the import the power cut interrupted still reads running"
    assert (run.found_pairs, run.imported, run.duplicates_skipped) == (5, 5, 0)


def test_no_import_is_left_reading_running_for_ever(delivery, monkeypatch):
    _a_power_cut_then_the_next_start(delivery, monkeypatch)

    assert [run.status for run in _runs() if run.status == "running"] == []


def test_every_account_of_the_delivery_is_asked_whether_it_signs_in(delivery, monkeypatch):
    """The review's last sentence: *those accounts stay unverified with nothing queued*."""
    _a_power_cut_then_the_next_start(delivery, monkeypatch)

    with session_scope() as session:
        accounts = {a.phone: a.import_id for a in session.scalars(select(Account))}
        proofs = {
            str(task.payload["phone"])
            for task in session.scalars(select(Task).where(Task.kind == "verify_account"))
        }
        run_id = session.scalar(select(ImportRun.id))
    assert sorted(accounts) == sorted(PHONES)
    assert set(accounts.values()) == {run_id}, "the accounts are spread over two imports"
    assert proofs == set(PHONES), f"not asked: {sorted(set(PHONES) - proofs)}"


def test_a_pair_the_first_attempt_took_is_not_read_a_second_time(delivery, monkeypatch):
    """Nor counted as a duplicate of itself: one answer for each pair of the delivery."""
    _a_power_cut_then_the_next_start(delivery, monkeypatch)

    with session_scope() as session:
        per_phone = dict(
            session.execute(
                select(ImportItem.phone, func.count(ImportItem.id)).group_by(ImportItem.phone)
            ).all()
        )
        outcomes = {item.outcome for item in session.scalars(select(ImportItem))}
    assert per_phone == dict.fromkeys(PHONES, 1)
    assert outcomes == {ImportItemOutcome.IMPORTED}


def test_an_attempt_the_vault_locked_under_carries_on_the_same_way(delivery, monkeypatch):
    """The worker's own sentence for this case was *the pairs already in are then
    duplicates, which is the normal outcome* — and their accounts were the ones nothing
    queued a proof for."""
    task_id = _queue(delivery)
    _breaks_at_the_third_pair(monkeypatch, LockedError("The vault is locked."))
    assert worker.run_once("w1") is True  # deferred: a locked vault is not a failure
    monkeypatch.undo()
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.PENDING
        task.next_run_at = task.created_at  # the vault is open again; no need to wait a minute

    assert worker.run_once("w1") is True

    runs = _runs()
    assert len(runs) == 1 and runs[0].status == "completed"
    assert (runs[0].found_pairs, runs[0].imported, runs[0].duplicates_skipped) == (5, 5, 0)
    assert runs[0].error is None, "the run still carries the failed attempt's sentence"


def test_importing_the_same_folder_again_is_still_a_new_import(delivery):
    """What must stay as it was (**B1**): a folder taken in a second time, by a second
    task, is a second run, and every pair in it is already held."""
    # No proofs queued, so the only task in the queue each time is the import itself.
    _queue(delivery, verify=False)
    assert worker.run_once("w1") is True
    _queue(delivery, verify=False)
    assert worker.run_once("w1") is True

    runs = _runs()
    assert [(run.imported, run.duplicates_skipped) for run in runs] == [(5, 0), (0, 5)]


def test_retry_after_stop_importing_carries_on_where_it_stopped(delivery, monkeypatch):
    """*Stop importing* ends the task, and *Retry* queues the same task again
    (`POST /tasks/{id}/retry`) — so it is the same run: what was taken stays taken, the rest
    is read, and the row stops saying *cancelled after 2 of 5*."""
    task_id = _queue(delivery, verify=False)
    asked: list[int] = []

    def task_cancelled(tid: int) -> bool:
        asked.append(tid)
        if len(asked) == 3:  # the operator presses Stop while the third pair is next
            with session_scope() as session:
                task = session.get(Task, tid)
                task.state, task.last_error = TaskState.DEAD, "cancelled by operator"
            return True
        return False

    monkeypatch.setattr(importing, "_task_cancelled", task_cancelled)
    assert worker.run_once("w1") is True
    monkeypatch.undo()
    stopped = _runs()
    assert len(stopped) == 1 and stopped[0].imported == 2
    assert "cancelled by the operator after 2 of 5" in (stopped[0].error or "")

    with session_scope() as session:  # what the retry route does
        task = session.get(Task, task_id)
        task.state, task.attempts, task.last_error = TaskState.PENDING, 0, None
        task.next_run_at = task.created_at
    assert worker.run_once("w1") is True

    runs = _runs()
    assert len(runs) == 1 and runs[0].status == "completed"
    assert (runs[0].found_pairs, runs[0].imported, runs[0].duplicates_skipped) == (5, 5, 0)
