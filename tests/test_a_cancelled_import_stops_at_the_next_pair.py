"""Cancel during an import stops it at the next pair, and the run row says exactly that.

``cancel_task`` marked a running import's task DEAD and the thread copied every remaining
pair regardless: an import "cancelled" at 40 of 120 finished all 120, the run row was left
reading *failed · cancelled by operator*, and the page said "nothing was copied" over a
folder that had been imported whole. The importer now reads its own task row between pairs
and stops at the next boundary — what is copied stays, the rest is never read.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import importing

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


def test_a_cancel_mid_import_stops_at_the_next_pair_and_keeps_what_landed(
    client, tmp_path, monkeypatch
):
    folder = tmp_path / "delivery"
    folder.mkdir()
    phones = [f"199988877{70 + i}" for i in range(5)]
    for phone in phones:
        _forge_pair(folder, phone)

    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {
                "source_path": str(folder),
                "verify_after": False,
                "check_proxies": False,
                "scan_conversations": False,
            },
        ).id

    # Whoever may start an import may stop it (`imports.run` alone, no `inventory.write`).
    token = _key(["imports.run"])
    checks: list[int] = []
    original = importing._task_cancelled

    def task_cancelled(tid: int) -> bool:
        checks.append(tid)
        if len(checks) == 3:
            # The operator presses Cancel while the third pair is next. Between pairs, so
            # the real route runs against a database nothing else is writing to.
            res = client.post(f"/api/v1/tasks/{tid}/cancel", headers={**LOCAL, "x-api-key": token})
            assert res.status_code == 200, res.text
            assert res.json()["state"] == "dead"
        return original(tid)

    monkeypatch.setattr(importing, "_task_cancelled", task_cancelled)

    assert worker.run_once("w1") is True

    # Asked before pairs 1, 2 and 3; the third answer was "stop", and it stopped.
    assert checks == [task_id, task_id, task_id]

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DEAD
        assert task.last_error == "cancelled by operator"
        # The last snapshot the worker wrote is the final one, unthrottled.
        progress = task.result["progress"]
        assert progress["status"] == "cancelled"
        assert (progress["processed"], progress["total"]) == (2, 5)

        run = session.scalar(select(ImportRun))
        assert run.finished_at is not None
        assert run.error == "cancelled by the operator after 2 of 5 pairs"
        assert (run.found_pairs, run.imported) == (2, 2)
        assert run.reconciles

        # What was copied stays: two accounts, two report lines, three pairs never read.
        assert session.scalar(select(func.count(Account.id))) == 2
        assert session.scalar(select(func.count(ImportItem.id))) == 2
        assert sorted(session.scalars(select(Account.phone))) == sorted(phones[:2])

    # The server names it for what it is, in the list and in the report.
    [row] = client.get("/api/v1/imports", headers={**LOCAL, "x-api-key": token}).json()
    assert row["status"] == "cancelled"
    assert row["error"] == "cancelled by the operator after 2 of 5 pairs"
    report = client.get(
        f"/api/v1/imports/{row['id']}/report", headers={**LOCAL, "x-api-key": token}
    )
    assert report.json()["status"] == "cancelled"
    assert report.json()["imported"] == 2


def test_an_import_nobody_cancels_asks_and_carries_on(client, tmp_path, monkeypatch):
    folder = tmp_path / "delivery"
    folder.mkdir()
    for phone in ("19998887781", "19998887782"):
        _forge_pair(folder, phone)
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {"source_path": str(folder), "verify_after": False, "check_proxies": False},
        ).id

    checks: list[int] = []
    original = importing._task_cancelled
    monkeypatch.setattr(
        importing, "_task_cancelled", lambda tid: checks.append(tid) or original(tid)
    )

    assert worker.run_once("w1") is True

    assert checks == [task_id, task_id]
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DONE
        run = session.scalar(select(ImportRun))
        assert run.error is None
        assert run.imported == 2
