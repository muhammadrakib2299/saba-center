"""A delivery of made-up pairs for the tests of the importer. Nothing here is a real account."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from sqlalchemy import select

from app.server import worker
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, ImportRun, Task

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}


def key_of(phone: str) -> bytes:
    """One session key a number, the same each time it is asked."""
    seed = phone.encode()
    return (seed * (256 // len(seed) + 1))[:256]


def session_file(path: Path, key: bytes) -> Path:
    """A session the importer can read: the one table and the one row it looks for."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute("INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (key,))
    con.commit()
    con.close()
    return path


def sidecar_file(path: Path, phone: str | None, **fields: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    said = {**SIDECAR, **({"phone": phone} if phone else {}), **fields}
    path.write_text(json.dumps(said), encoding="utf-8")
    return path


def pair(folder: Path, phone: str, *, name: str | None = None, **fields: object) -> None:
    """``<name>.session`` and ``<name>.json``, both saying ``phone``."""
    stem = name or phone
    session_file(folder / f"{stem}.session", key_of(phone))
    sidecar_file(folder / f"{stem}.json", phone, **fields)


def import_folder(folder: Path, *, verify: bool = False) -> int:
    """The whole import, through the worker's own task. Returns the run's id."""
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {"source_path": str(folder), "verify_after": verify, "check_proxies": False},
        ).id
    assert worker.run_once("w1") is True
    with session_scope() as session:
        return int(session.get(Task, task_id).result["import_id"])


def outcomes(import_id: int) -> list[tuple[str, str, str]]:
    """``(number, outcome, detail)`` for every item of the run, in the order it was written."""
    with session_scope() as session:
        return [
            (item.phone, item.outcome.value, item.detail or "")
            for item in session.scalars(
                select(ImportItem).where(ImportItem.import_id == import_id).order_by(ImportItem.id)
            )
        ]


def run_of(import_id: int) -> ImportRun:
    with session_scope() as session:
        run = session.get(ImportRun, import_id)
        session.expunge(run)
        return run


def held() -> list[str]:
    with session_scope() as session:
        return sorted(session.scalars(select(Account.phone)))
