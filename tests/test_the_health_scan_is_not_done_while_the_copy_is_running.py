"""An import's health scan is not done while its copy is still running.

Found on the owner's installed app (2026-11-29, 0.2.3): *This page could not be drawn* on
Imports, thrown by React as *Maximum update depth exceeded*.

``GET /imports/{id}/scan`` says ``done`` when no dial is left queued. The dials are queued by
the import's own task once the copy has ended (``worker._import_path``), so for the whole length
of the copy none is queued *yet* — and the scan answered ``done: true`` for a run that had not
finished taking its files in. The wizard reads ``done`` as the end of the run: a page that was
following an import still copying handed its panel back, saw the import still listed as running,
followed it again, read the same answer, and went round until React stopped the page
(``app/web/src/features/imports/runFollow.ts`` holds the page's half).

Held here:

* a run whose copy is still going has no finished scan, however few dials are queued;
* nor has one in the moment between the copy ending and its task queueing the dials;
* a copy that has ended with no dial asked for — the operator skipped the scan — is done, as
  it always was.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}
SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
PHONES = [f"199977755{40 + i}" for i in range(3)]


def _forge_pair(folder: Path, phone: str) -> None:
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
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


def _key() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="importer", scopes=["imports.run"]).token
    return {**LOCAL, "x-api-key": token}


def _imported(folder: Path, *, verify_after: bool = True) -> tuple[int, int]:
    """Take the folder in with the worker: the run's id and its task's."""
    folder.mkdir()
    for phone in PHONES:
        _forge_pair(folder, phone)
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {
                "source_path": str(folder),
                "verify_after": verify_after,
                "check_proxies": False,
                "scan_conversations": False,
            },
        ).id
    assert worker.run_once("w1") is True
    with session_scope() as session:
        run = session.scalar(select(ImportRun))
        assert run is not None and run.finished_at is not None and run.imported == len(PHONES)
        return run.id, task_id


def _no_dial_queued_yet() -> None:
    """As it is until the copy's task has ended: the accounts are in, and nothing asks about
    them yet."""
    with session_scope() as session:
        session.execute(delete(Task).where(Task.kind == "verify_account"))


def _scan(client: TestClient, import_id: int) -> dict:
    answer = client.get(f"/api/v1/imports/{import_id}/scan", headers=_key())
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_run_still_being_copied_has_no_finished_scan(client, tmp_path):
    import_id, _task_id = _imported(tmp_path / "delivery")
    _no_dial_queued_yet()
    with session_scope() as session:
        session.get(ImportRun, import_id).finished_at = None  # the copy is still going

    body = _scan(client, import_id)

    assert body["total"] == len(PHONES) and body["pending"] == 0
    assert body["done"] is False, "a copy still running was called a finished scan"


def test_the_moment_before_the_copys_task_queues_the_dials_is_not_done_either(client, tmp_path):
    """The run row is closed inside the copy, and the dials are queued by the task after it."""
    import_id, task_id = _imported(tmp_path / "delivery")
    _no_dial_queued_yet()
    with session_scope() as session:
        task = session.get(Task, task_id)
        task.state = TaskState.LEASED
        task.result = {"progress": {"import_id": import_id, "processed": 3, "total": 3}}

    assert _scan(client, import_id)["done"] is False

    # Another folder's copy is not this run's.
    with session_scope() as session:
        session.get(Task, task_id).result = {"progress": {"import_id": import_id + 1}}

    assert _scan(client, import_id)["done"] is True


def test_a_copy_that_ended_with_no_scan_asked_for_is_done(client, tmp_path):
    import_id, _task_id = _imported(tmp_path / "delivery", verify_after=False)

    body = _scan(client, import_id)

    assert body["verification_skipped"] is True
    assert body["done"] is True


def test_a_copy_that_ended_is_done_when_its_last_dial_is(client, tmp_path):
    import_id, _task_id = _imported(tmp_path / "delivery")

    assert _scan(client, import_id)["done"] is False, "three dials are queued"

    with session_scope() as session:
        for task in session.scalars(select(Task).where(Task.kind == "verify_account")):
            task.state = TaskState.DONE

    assert _scan(client, import_id)["done"] is True
