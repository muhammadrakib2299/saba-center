"""A folder imported again does not bring its dead numbers back to be asked again.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I5**). A number Telegram
refused is set aside as *dead* or *banned* and kept (**D69**), and a **fresh** pair for that
number — the registrator has made the session again — takes it back through the ordinary
workflow. Nothing asked whether the pair was fresh. Importing a folder a second time is the
documented way to work (**B1**), and every dead number in it arrived with the same file
Telegram had already refused: copied over itself, its verdict wiped, back to *unverified*,
and dialled again. A delivery with two hundred dead numbers was two hundred dials at every
re-import, and two hundred rows that left the Dead tab until Telegram said it again.

The question is whether it is the same **session**, and a session is its key. Not its file:
the stored copy is a SQLite database that every dial writes to, so its bytes differ from the
delivery's after the first verification, and a hash of the file would call the same session
new.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    ImportItemOutcome,
    QuarantineReason,
)
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, Task
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.schema import ensure_schema
from app.server.services import inventory

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
DEAD, ALIVE = "19998887770", "19998887771"
THE_KEY = bytes(range(256))
A_NEW_KEY = bytes(reversed(range(256)))


def _forge_pair(folder: Path, phone: str, key: bytes = THE_KEY) -> None:
    """A session file the importer can read: the one table and the one row it looks for."""
    path = folder / f"{phone}.session"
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
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR}))


@pytest.fixture
def delivery(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    folder = tmp_path / "delivery"
    folder.mkdir()
    for phone in (DEAD, ALIVE):
        _forge_pair(folder, phone)
    yield folder
    secret_box.lock()


def _import(folder: Path, *, verify: bool = False) -> int:
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {"source_path": str(folder), "verify_after": verify, "check_proxies": False},
        ).id
    assert worker.run_once("w1") is True
    with session_scope() as session:
        return int(session.get(Task, task_id).result["import_id"])


def _telegram_refuses(phone: str) -> None:
    """What verification does with Telegram's *this session is gone* (**D69**)."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        account.verify_result = "dead"  # `record_verification`, which runs just before
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram no longer knows this session's key (AUTH_KEY_UNREGISTERED)",
            actor="worker",
        )


def _account(phone: str) -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        session.expunge(account)
        return account


def _outcome(import_id: int, phone: str) -> ImportItemOutcome:
    with session_scope() as session:
        return session.scalar(
            select(ImportItem.outcome).where(
                ImportItem.import_id == import_id, ImportItem.phone == phone
            )
        )


def _proofs_queued_for(phone: str) -> int:
    with session_scope() as session:
        return len(
            [
                task
                for task in session.scalars(select(Task).where(Task.kind == "verify_account"))
                if task.payload.get("phone") == phone
            ]
        )


def test_the_same_dead_session_is_already_held(delivery):
    _import(delivery)
    _telegram_refuses(DEAD)

    again = _import(delivery, verify=True)

    assert _outcome(again, DEAD) is ImportItemOutcome.DUPLICATE, (
        "the file Telegram already refused was imported again"
    )
    account = _account(DEAD)
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.DEAD, "the verdict was wiped"
    assert account.verify_result == "dead"
    assert _proofs_queued_for(DEAD) == 0, "a session Telegram refused was queued to be asked again"


def test_it_is_the_same_session_after_a_dial_has_written_to_the_stored_file(delivery):
    """Every dial writes to the stored copy — SQLite bumps its change counter, Telethon adds
    its tables. The bytes differ from the delivery's; the session is the one it was."""
    _import(delivery)
    _telegram_refuses(DEAD)
    stored = Vault().session_path(DEAD)
    con = sqlite3.connect(stored)
    con.execute("CREATE TABLE entities (id INTEGER PRIMARY KEY, hash INTEGER)")
    con.execute("INSERT INTO entities VALUES (777000, 0)")
    con.commit()
    con.close()
    assert stored.read_bytes() != (delivery / f"{DEAD}.session").read_bytes()

    again = _import(delivery, verify=True)

    assert _outcome(again, DEAD) is ImportItemOutcome.DUPLICATE
    assert _account(DEAD).disposition is AccountDisposition.DEAD


def test_a_session_the_registrator_made_again_still_comes_back(delivery):
    """What the rule is for, and must go on doing: a new key for a dead number."""
    _import(delivery)
    _telegram_refuses(DEAD)
    _forge_pair(delivery, DEAD, key=A_NEW_KEY)

    again = _import(delivery, verify=True)

    assert _outcome(again, DEAD) is ImportItemOutcome.IMPORTED
    account = _account(DEAD)
    assert account.availability is Availability.UNVERIFIED
    assert account.disposition is None
    assert _proofs_queued_for(DEAD) == 1


def test_a_number_in_stock_is_a_duplicate_as_it_always_was(delivery):
    _import(delivery)

    again = _import(delivery)

    assert _outcome(again, ALIVE) is ImportItemOutcome.DUPLICATE


def test_a_stored_session_that_cannot_be_read_does_not_block_the_fresh_pair(delivery):
    """If the copy in the vault is gone or unreadable there is nothing to compare with, and
    the pair in hand is the only session there is: it comes back, as before."""
    _import(delivery)
    _telegram_refuses(DEAD)
    Vault().session_path(DEAD).write_bytes(b"not a session database")

    again = _import(delivery)

    assert _outcome(again, DEAD) is ImportItemOutcome.IMPORTED
