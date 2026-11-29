"""An import that is queued but not yet started is on ``/imports/active``.

The run row is created when the worker *starts* the task, and the endpoint listed only run
rows — so an import queued behind other work, waiting for the vault, or sitting there with the
worker down was invisible to a refreshed page, which re-attaches only from here. The wizard
came back empty while a task it could have been watching sat in the queue.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import ImportRun, Task
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key() -> str:
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="watcher", scopes=[]).token


def test_a_queued_import_is_listed_with_its_task_and_no_run_row(client, tmp_path):
    token = _key()
    folder = tmp_path / "delivery"
    folder.mkdir()

    assert client.get("/api/v1/imports/active", headers={**LOCAL, "x-api-key": token}).json() == []

    with session_scope() as session:
        task_id = worker.enqueue(session, "import_path", {"source_path": str(folder)}).id

    [entry] = client.get("/api/v1/imports/active", headers={**LOCAL, "x-api-key": token}).json()
    assert entry["import_id"] is None
    assert entry["task_id"] == task_id
    assert entry["task_state"] == "pending"
    assert entry["status"] == "queued"
    assert entry["source_path"] == str(folder)
    assert entry["started_at"]

    # Leased and not yet writing its run row: still one entry, now "starting".
    with session_scope() as session:
        task = session.get(Task, task_id)
        task.state = TaskState.LEASED
        task.lease_owner = "w1"
    [entry] = client.get("/api/v1/imports/active", headers={**LOCAL, "x-api-key": token}).json()
    assert (entry["import_id"], entry["status"], entry["task_state"]) == (
        None,
        "starting",
        "leased",
    )

    # Once the run row exists it is the entry, and the task is not listed a second time.
    with session_scope() as session:
        session.add(ImportRun(source_path=str(folder), source_kind="folder"))
    [entry] = client.get("/api/v1/imports/active", headers={**LOCAL, "x-api-key": token}).json()
    assert entry["import_id"] is not None
    assert entry["task_id"] == task_id
    assert entry["status"] == "running"

    # A cancelled task is not an active import.
    with session_scope() as session:
        session.get(Task, task_id).state = TaskState.DEAD
        for run in session.query(ImportRun):
            run.finished_at = run.started_at
            run.error = "cancelled by operator"
    assert client.get("/api/v1/imports/active", headers={**LOCAL, "x-api-key": token}).json() == []
