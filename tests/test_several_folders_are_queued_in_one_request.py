"""Several folders are queued in one request, and taken in the order given (D264).

A delivery day is ten or twelve folders, and the Imports page took one: type a path, wait
for its pre-scan, import it, wait for the copy, and only then the next — an afternoon of
standing over it. ``POST /imports/batch`` takes them all. Each folder is still its own
import, with its own run, report and health scan; the lane takes them in the order typed;
and one that cannot be read is said, in its place in the list, without holding up the rest.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server import worker
from app.server.api.routes import imports as routes
from app.server.domain.states import TaskState
from app.server.infra.db import get_engine, session_scope
from app.server.infra.models import Account, AuditEvent, ImportRun, Task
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


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="importer", scopes=["imports.run"]).token
    return {**LOCAL, "x-api-key": token}


def forge_pair(folder: Path, phone: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / f"{phone}.session")
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute(
        "INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (bytes(range(256)),)
    )
    con.commit()
    con.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR}))


def folders(tmp_path: Path, count: int, pairs: int = 2) -> list[Path]:
    made = []
    for number in range(count):
        folder = tmp_path / f"delivery-{number:02d}"
        for index in range(pairs):
            forge_pair(folder, f"19990{number:02d}{index:04d}")
        made.append(folder)
    return made


def test_every_folder_is_queued_and_one_that_cannot_be_read_is_said_in_its_place(
    client, headers, tmp_path
):
    first, second, third = folders(tmp_path, 3)
    missing = tmp_path / "not-there"
    asked = [str(first), str(missing), str(second), f"  {first}  ", str(third)]

    res = client.post("/api/v1/imports/batch", json={"source_paths": asked}, headers=headers)

    assert res.status_code == 202, res.text
    body = res.json()
    assert (body["queued"], body["refused"]) == (3, 1)
    items = body["items"]
    assert [item["source_path"] for item in items] == asked  # as typed, in the order typed
    assert items[1]["task"] is None and items[1]["error"]
    assert [bool(item["error"]) for item in items] == [False, True, False, False, False]
    # The folder typed twice is one import, named both times.
    assert items[3]["task"]["id"] == items[0]["task"]["id"] and items[3]["already_queued"]
    assert not items[0]["already_queued"]
    with session_scope() as session:
        queued = session.scalars(
            select(Task).where(Task.kind == "import_path").order_by(Task.id)
        ).all()
        assert [task.payload["source_path"] for task in queued] == [
            str(first),
            str(second),
            str(third),
        ]
        assert all(task.state is TaskState.PENDING for task in queued)
        # Each is on the record as asked for, as one typed alone is.
        asked_for = session.scalar(
            select(func.count(AuditEvent.id)).where(AuditEvent.action == "import.requested")
        )
        assert asked_for == 3


def _another_writer_gets_in(database: str) -> bool:
    """Can a second connection begin a write right now? It waits half a second, no more."""
    other = sqlite3.connect(database, timeout=0.5)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError as exc:
        assert "locked" in str(exc), exc
        return False
    finally:
        other.close()


def test_no_folder_is_looked_at_while_the_database_is_held(client, headers, tmp_path, monkeypatch):
    """Looking at a folder is work on a disk: a ``.zip`` is unpacked whole, and a share that
    does not answer is waited for. Done after the first folder had been queued, it was done
    with the database's one writer held, and the import in flight, the claim and every
    verdict waited behind it (found in review, 2026-12-23)."""
    made = folders(tmp_path, 3)
    database = get_engine().url.database
    real = routes.validate_source
    free: list[bool] = []

    def validate_source(typed, *args, **kwargs):
        free.append(_another_writer_gets_in(database))
        return real(typed, *args, **kwargs)

    monkeypatch.setattr(routes, "validate_source", validate_source)

    res = client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(folder) for folder in made]},
        headers=headers,
    )

    assert res.status_code == 202, res.text
    assert res.json()["queued"] == 3
    assert free == [True, True, True]


def test_the_folders_are_taken_in_the_order_given(client, headers, tmp_path):
    made = folders(tmp_path, 4)
    order = [made[2], made[0], made[3], made[1]]

    res = client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(folder) for folder in order], "note": "Tuesday"},
        headers=headers,
    )
    assert res.status_code == 202, res.text

    for _ in order:
        assert worker.run_once("w1") is True
    with session_scope() as session:
        runs = session.scalars(select(ImportRun).order_by(ImportRun.id)).all()
        assert [run.source_path for run in runs] == [str(folder) for folder in order]
        assert all(run.finished_at is not None and run.imported == 2 for run in runs)
        assert {run.operator_note for run in runs} == {"Tuesday"}
        assert session.scalar(select(func.count(Account.id))) == 8


def test_a_folder_already_being_imported_is_named_not_queued_again(client, headers, tmp_path):
    first, second = folders(tmp_path, 2)
    alone = client.post("/api/v1/imports", json={"source_path": str(first)}, headers=headers)
    assert alone.status_code == 202

    res = client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(first), str(second)]},
        headers=headers,
    )

    body = res.json()
    assert (body["queued"], body["refused"]) == (1, 0)
    assert body["items"][0]["task"]["id"] == alone.json()["id"]
    assert body["items"][0]["already_queued"] and not body["items"][1]["already_queued"]
    with session_scope() as session:
        assert session.scalar(select(func.count(Task.id)).where(Task.kind == "import_path")) == 2


def test_nothing_is_queued_while_the_vault_is_locked(client, headers, tmp_path):
    made = folders(tmp_path, 2)
    secret_box.lock()

    res = client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(folder) for folder in made]},
        headers=headers,
    )

    assert res.status_code == 409, res.text
    with session_scope() as session:
        assert session.scalar(select(func.count(Task.id)).where(Task.kind == "import_path")) == 0
    secret_box.unlock(b"12345678901234567890123456789012")


def test_a_request_without_the_permission_queues_nothing(client, tmp_path):
    from app.server.services import api_keys

    made = folders(tmp_path, 1)
    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=["inventory.write"]).token

    res = client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(made[0])]},
        headers={**LOCAL, "x-api-key": token},
    )

    assert res.status_code in (401, 403)
    with session_scope() as session:
        assert session.scalar(select(func.count(Task.id)).where(Task.kind == "import_path")) == 0


def test_the_page_can_see_the_whole_queue_and_how_far_the_one_running_is(client, headers, tmp_path):
    made = folders(tmp_path, 8)
    client.post(
        "/api/v1/imports/batch",
        json={"source_paths": [str(folder) for folder in made]},
        headers=headers,
    )

    waiting = client.get("/api/v1/imports/active", headers=headers).json()
    assert len(waiting) == 8 and {entry["status"] for entry in waiting} == {"queued"}
    assert {entry["source_path"] for entry in waiting} == {str(folder) for folder in made}

    assert worker.run_once("w1") is True  # the first folder is taken, whole
    left = client.get("/api/v1/imports/active", headers=headers).json()
    assert len(left) == 7 and str(made[0]) not in {entry["source_path"] for entry in left}


def test_an_entry_says_how_many_pairs_are_done(client, headers, tmp_path):
    """The queue is drawn from one request: the page does not ask about each folder's task."""
    (folder,) = folders(tmp_path, 1)
    with session_scope() as session:
        run = ImportRun(source_path=str(folder), source_kind="folder")
        session.add(run)
        session.add(
            Task(
                kind="import_path",
                state=TaskState.LEASED,
                payload={"source_path": str(folder)},
                result={"progress": {"processed": 1200, "total": 3334, "status": "running"}},
            )
        )

    (entry,) = client.get("/api/v1/imports/active", headers=headers).json()

    assert (entry["status"], entry["processed"], entry["total"]) == ("running", 1200, 3334)
