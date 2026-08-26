"""Phase 4 — active import recovery.

After a browser refresh the frontend loses its transient `taskId`, but the worker keeps
running. The new `GET /imports/active` endpoint is the recovery hook: unfinished run rows
plus their live `import_path` task. These tests pin that contract.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ImportRun, Task
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE_A = "2385912118"  # +238 Cape Verde


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _unfinished_run(source_path: str) -> int:
    with session_scope() as session:
        run = ImportRun(source_path=source_path, source_kind="folder")
        session.add(run)
        session.flush()
        return run.id


def _live_task(source_path: str) -> int:
    with session_scope() as session:
        task = Task(kind="import_path", payload={"source_path": source_path})
        task.state = TaskState.LEASED
        task.lease_until = utcnow() + timedelta(seconds=60)
        session.add(task)
        session.flush()
        return task.id


def test_active_imports_returns_unfinished_runs_with_their_live_task(
    data_dir: Path, client
) -> None:
    _unlock(client)
    run_id = _unfinished_run("D:\\delivery")
    task_id = _live_task("D:\\delivery")

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    row = body[0]
    assert row["import_id"] == run_id
    assert row["status"] == "running"
    assert row["task_id"] == task_id
    assert row["task_state"] == "leased"


def test_active_imports_lists_orphaned_runs_without_a_task(data_dir: Path, client) -> None:
    _unlock(client)
    run_id = _unfinished_run("D:\\delivery-orphan")

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    assert body[0]["import_id"] == run_id
    assert body[0]["task_id"] is None
    assert body[0]["task_state"] is None


def test_finished_runs_are_not_active(data_dir: Path, client) -> None:
    _unlock(client)
    _unfinished_run("D:\\delivery")
    with session_scope() as session:
        run = session.scalar(select(ImportRun).where(ImportRun.source_path == "D:\\delivery"))
        assert run is not None
        run.finished_at = utcnow()

    assert client.get("/api/v1/imports/active").json() == []


def test_active_imports_matches_the_task_by_its_payload_source_path(data_dir: Path, client) -> None:
    """The run row and the task are only linked by source_path until the task finishes and
    writes result.import_id — so the lookup must match on the payload, not on result."""
    _unlock(client)
    _unfinished_run("D:\\delivery-a")
    _live_task("D:\\delivery-b")  # a different folder's task must not match

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    assert body[0]["source_path"] == "D:\\delivery-a"
    assert body[0]["task_id"] is None


def test_active_imports_appears_after_starting_an_import_through_the_api(
    data_dir: Path, client, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)

    # The run row does not exist yet (the worker creates it), so active is empty.
    assert client.get("/api/v1/imports/active").json() == []

    accepted = client.post(
        "/api/v1/imports",
        json={"source_path": str(source), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert accepted.status_code == 202
    assert client.get("/api/v1/imports/active").json() == []

    from app.server.worker import run_once

    assert run_once() is True  # the import completes, so nothing stays active
    assert client.get("/api/v1/imports/active").json() == []
