"""A delivery whose import did not finish is kept, so the rest of it can still be imported.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I4**). A delivery sent to the
app — from the upload page, over WiFi or the tunnel, or pushed by a program — is an archive
the app keeps until the operator accepts it, and a tree of plaintext sessions it unpacks for
the import. When the import is over, both go: a year of deliveries must not be a year of live
credentials on disk.

*Over* included **stopped**. *Stop importing* at pair 40 of 500 removed the unpacked tree and
the archive it came from — the 460 pairs nobody had imported, gone, under a message that said
*"the folder is untouched"*. The same for an import cancelled before it started, and for one
that gave up after three attempts.

The unpacked tree still goes in every case: it is the working copy, and it is plaintext. The
**archive** now goes only when the import finished. Otherwise the delivery is put back as it
was before it was accepted — pending, on its card — and accepting it again imports the rest.
"""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.api.routes import imports as import_routes
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import importing, incoming_deliveries

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
PHONES = [f"199988877{70 + i}" for i in range(5)]


def _session_bytes(tmp_path: Path, phone: str) -> bytes:
    """A session file the importer can read: the one table and the one row it looks for."""
    path = tmp_path / f"forge-{phone}.session"
    con = sqlite3.connect(path)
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
    return path.read_bytes()


@pytest.fixture
def delivery(tmp_path):
    """Five pairs, sent to the app as one archive and accepted: unpacked, with its import
    queued — as the Imports page leaves it."""
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for phone in PHONES:
            zf.writestr(f"{phone}.session", _session_bytes(tmp_path, phone))
            zf.writestr(f"{phone}.json", json.dumps({"phone": phone, **SIDECAR}))
    staged = incoming_deliveries.stage_incoming_delivery(
        content=buf.getvalue(), filename="batch.zip", sender="a phone on the WiFi"
    )
    yield staged["id"]
    secret_box.lock()


def _accept(delivery_id: str) -> tuple[int, Path]:
    _manifest, source = incoming_deliveries.extract_and_accept_delivery(delivery_id)
    with session_scope() as session:
        task = worker.enqueue(
            session,
            "import_path",
            {"source_path": str(source), "verify_after": False, "check_proxies": False},
        )
        return task.id, Path(source)


def _archive(delivery_id: str) -> Path:
    return incoming_deliveries.get_incoming_dir() / delivery_id / "batch.zip"


def _card(delivery_id: str) -> dict:
    return incoming_deliveries.get_incoming_delivery(delivery_id)


def _held() -> list[str]:
    with session_scope() as session:
        return sorted(session.scalars(select(Account.phone)))


def _stopped_at_the_third_pair(monkeypatch) -> None:
    asked: list[int] = []

    def task_cancelled(tid: int) -> bool:
        asked.append(tid)
        if len(asked) == 3:  # the operator presses Stop importing
            with session_scope() as session:
                import_routes._cancel(session, session.get(Task, tid), actor="operator")
            return True
        return False

    monkeypatch.setattr(importing, "_task_cancelled", task_cancelled)


# ------------------------------------------------------------------ what must stay as it was


def test_a_finished_import_leaves_neither_the_tree_nor_the_archive(delivery):
    _task, source = _accept(delivery)

    assert worker.run_once("w1") is True

    assert _held() == sorted(PHONES)
    assert not source.exists(), "plaintext sessions were left unpacked"
    assert not _archive(delivery).exists(), "the archive outlived the import it was for"
    assert _card(delivery)["status"] == "accepted"


# ------------------------------------------------------------------ an import that did not finish


def test_stop_importing_keeps_the_delivery(delivery, monkeypatch):
    _task, source = _accept(delivery)
    _stopped_at_the_third_pair(monkeypatch)

    assert worker.run_once("w1") is True

    assert len(_held()) == 2
    assert not source.exists(), "the plaintext working copy is not kept"
    assert _archive(delivery).exists(), "the pairs nobody had imported went with the stop"
    card = _card(delivery)
    assert card["status"] == "pending", "the card cannot be accepted again"
    assert card.get("stopped_at"), "the card does not say its import was stopped"


def test_the_rest_of_a_stopped_delivery_can_be_imported(delivery, monkeypatch):
    """The point of keeping it: accept the card again, and what was taken is skipped."""
    _accept(delivery)
    _stopped_at_the_third_pair(monkeypatch)
    assert worker.run_once("w1") is True
    monkeypatch.undo()

    _accept(delivery)
    assert worker.run_once("w1") is True

    assert _held() == sorted(PHONES)
    with session_scope() as session:
        second = session.scalars(select(ImportRun).order_by(ImportRun.id.desc())).first()
        assert (second.imported, second.duplicates_skipped) == (3, 2)
    # …and now that it is finished, the archive goes.
    assert not _archive(delivery).exists()


def test_an_import_cancelled_before_it_started_keeps_the_delivery(delivery):
    """Nothing at all had been imported, and the whole delivery was removed."""
    task_id, source = _accept(delivery)

    with session_scope() as session:
        import_routes._cancel(session, session.get(Task, task_id), actor="operator")

    assert _held() == []
    assert not source.exists()
    assert _archive(delivery).exists()
    assert _card(delivery)["status"] == "pending"


def test_an_import_that_gave_up_keeps_the_delivery(delivery, monkeypatch):
    task_id, source = _accept(delivery)

    def scan(_source):
        raise OSError("the disk is not answering")

    monkeypatch.setattr(importing, "scan", scan)
    for _ in range(3):
        with session_scope() as session:
            task = session.get(Task, task_id)
            task.next_run_at = task.created_at
        assert worker.run_once("w1") is True

    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.DEAD
    assert not source.exists()
    assert _archive(delivery).exists()
    assert _card(delivery)["status"] == "pending"


def test_stop_says_whose_the_files_were(delivery, monkeypatch):
    """The page says *the folder is untouched* for a folder of the operator's. For a delivery
    it has to say something else, and it is told which it was."""
    _accept(delivery)
    _stopped_at_the_third_pair(monkeypatch)
    assert worker.run_once("w1") is True
    with session_scope() as session:
        run_id = session.scalar(select(ImportRun.id))
        answer = import_routes.stop_source_kind(session.get(ImportRun, run_id).source_path)

    assert answer == "delivery"
    assert import_routes.stop_source_kind("/home/operator/batches/07") == "folder"
