"""*Stop importing* stops everything an import still has running (2026-11-09).

The Imports page had a *Cancel* on the copy step and nothing on the health scan. A stop pressed
on a 1,326-pair folder stopped the copy at the next pair — and the worker then scheduled the
scan for what had been copied, so hundreds of dials ran for the rest of the hour with nothing on
the page to press. Now one button, ``POST /imports/{id}/stop``, covers both halves: the copy is
cancelled as before (and schedules **no** scan for what it took), and every dial of the scan not
yet started is withdrawn — a dial already in flight finishes and records its verdict, because a
thread cannot be interrupted mid-dial (**B23**). What was copied stays, unverified, and *Scan
again* asks for it when the operator is ready.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import importing
from app.server.services.importing import STOPPED_BY_OPERATOR

LOCAL = {"host": "127.0.0.1:8765"}
SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}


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


def _key(scopes: list[str]) -> str:
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="importer", scopes=scopes).token


def _import(folder: Path, phones: list[str], *, verify_after: bool = True) -> int:
    """Take the folder in with the worker and return the run's id."""
    folder.mkdir()
    for phone in phones:
        _forge_pair(folder, phone)
    with session_scope() as session:
        worker.enqueue(
            session,
            "import_path",
            {
                "source_path": str(folder),
                "verify_after": verify_after,
                "check_proxies": False,
                "scan_conversations": False,
            },
        )
    assert worker.run_once("w1") is True
    with session_scope() as session:
        run = session.scalar(select(ImportRun))
        assert run is not None and run.finished_at is not None
        return run.id


def _verify_tasks() -> list[Task]:
    with session_scope() as session:
        rows = session.scalars(
            select(Task).where(Task.kind == "verify_account").order_by(Task.id)
        ).all()
        session.expunge_all()
        return rows


def test_a_stop_during_the_scan_withdraws_every_dial_not_yet_started(client, tmp_path):
    phones = [f"199988866{40 + i}" for i in range(4)]
    import_id = _import(tmp_path / "delivery", phones)
    token = _key(["imports.run"])

    queued = _verify_tasks()
    assert len(queued) == 4 and all(t.state is TaskState.PENDING for t in queued)

    # One dial is in flight — a worker has it leased — and the exit check is queued beside them.
    with session_scope() as session:
        leased = session.get(Task, queued[0].id)
        leased.state = TaskState.LEASED
        leased.lease_owner = "w2"
        leased.lease_until = datetime.now(UTC) + timedelta(minutes=10)
        worker.enqueue(session, "check_proxies", {"proxy_ids": [1], "import_id": import_id})

    res = client.post(f"/api/v1/imports/{import_id}/stop", headers={**LOCAL, "x-api-key": token})
    assert res.status_code == 200, res.text
    assert res.json() == {
        "import_id": import_id,
        "copy_stopped": False,
        "stopped": 3,
        "finishing": 1,
        "exit_checks": 1,
        # Whose files it was reading, for the sentence the page says about them (review I4).
        "source": "folder",
    }

    with session_scope() as session:
        rows = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
        states = {row.id: (row.state, row.last_error) for row in rows}
        # The leased dial is left to finish; the other three never start.
        assert states[queued[0].id] == (TaskState.LEASED, None)
        for row in queued[1:]:
            assert states[row.id] == (TaskState.DEAD, STOPPED_BY_OPERATOR)
        exit_check = session.scalar(select(Task).where(Task.kind == "check_proxies"))
        assert (exit_check.state, exit_check.last_error) == (TaskState.DEAD, STOPPED_BY_OPERATOR)

    # The scan says what happened: three not dialled, one still finishing, so not done yet.
    scan = client.get(f"/api/v1/imports/{import_id}/scan", headers={**LOCAL, "x-api-key": token})
    assert scan.status_code == 200, scan.text
    body = scan.json()
    assert (body["stopped"], body["pending"], body["checked"], body["done"]) == (3, 1, 0, False)
    assert body["outcomes"]["stopped"] == 3

    # The dial in flight lands its verdict, and the scan is done with the three still unasked.
    with session_scope() as session:
        done = session.get(Task, queued[0].id)
        done.state = TaskState.DONE
        done.lease_owner = None
        done.lease_until = None
        account = session.get(Account, done.account_id)
        account.verify_result = "alive"
    body = client.get(
        f"/api/v1/imports/{import_id}/scan", headers={**LOCAL, "x-api-key": token}
    ).json()
    assert (body["stopped"], body["pending"], body["checked"], body["done"]) == (3, 0, 1, True)

    # Pressed again: nothing left to stop, and no complaint about it.
    again = client.post(f"/api/v1/imports/{import_id}/stop", headers={**LOCAL, "x-api-key": token})
    assert again.status_code == 200
    assert again.json() == {
        "import_id": import_id,
        "copy_stopped": False,
        "stopped": 0,
        "finishing": 0,
        "exit_checks": 0,
        "source": "folder",
    }


def test_a_stop_during_the_copy_stops_at_the_next_pair_and_schedules_no_scan(
    client, tmp_path, monkeypatch
):
    folder = tmp_path / "delivery"
    folder.mkdir()
    phones = [f"199988855{30 + i}" for i in range(5)]
    for phone in phones:
        _forge_pair(folder, phone)
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {
                "source_path": str(folder),
                "verify_after": True,
                "check_proxies": False,
                "scan_conversations": False,
            },
        ).id

    token = _key(["imports.run"])
    checks: list[int] = []
    original = importing._task_cancelled

    def task_cancelled(tid: int) -> bool:
        checks.append(tid)
        if len(checks) == 3:
            # The operator presses *Stop importing* while the third pair is next. The page
            # stops the run by its id, not by its task.
            with session_scope() as session:
                run_id = session.scalar(select(ImportRun.id))
            res = client.post(
                f"/api/v1/imports/{run_id}/stop", headers={**LOCAL, "x-api-key": token}
            )
            assert res.status_code == 200, res.text
            assert res.json()["copy_stopped"] is True
            assert res.json()["stopped"] == 0  # nothing of the scan was queued yet
        return original(tid)

    monkeypatch.setattr(importing, "_task_cancelled", task_cancelled)
    assert worker.run_once("w1") is True
    assert checks == [task_id, task_id, task_id]

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DEAD
        assert task.last_error == "cancelled by operator"
        run = session.scalar(select(ImportRun))
        assert run.error == "cancelled by the operator after 2 of 5 pairs"
        assert (run.found_pairs, run.imported) == (2, 2)
        # The page can offer to scan what was copied: the run's id rides on the progress.
        assert task.result["progress"]["import_id"] == run.id
        # Two accounts landed, unverified — and nothing was queued to dial them.
        assert session.scalar(select(func.count(Account.id))) == 2
        assert session.scalar(select(func.count(Task.id)).where(Task.kind == "verify_account")) == 0

    # *Scan again* is how the operator asks for them, when ready.
    res = client.post(f"/api/v1/imports/{run.id}/rescan", headers={**LOCAL, "x-api-key": token})
    assert res.status_code == 202, res.text
    assert res.json()["verify_queued"] == 2


def test_the_stop_needs_the_import_permission_and_a_real_import(client, tmp_path):
    import_id = _import(tmp_path / "delivery", ["19998884421"])
    reader = _key(["sales.manage"])
    assert (
        client.post(
            f"/api/v1/imports/{import_id}/stop", headers={**LOCAL, "x-api-key": reader}
        ).status_code
        == 403
    )
    importer = _key(["imports.run"])
    assert (
        client.post(
            f"/api/v1/imports/{import_id + 99}/stop", headers={**LOCAL, "x-api-key": importer}
        ).status_code
        == 404
    )
    # And the dial for the one account is still queued: a refused stop stops nothing.
    assert [t.state for t in _verify_tasks()] == [TaskState.PENDING]
