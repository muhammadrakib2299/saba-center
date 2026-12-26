"""Half a pair that arrives for a number already in stock is not shelved as an orphan.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I6**). A lone ``.session`` or a
lone ``.json`` is held in quarantine to wait for its other half (**B2**). That question was
asked before *do we already hold this number?* — so half a pair for an account in stock was
filed as an orphan waiting for a half that is already in the vault, and stayed there.

For one case that is a real loss. A registrator that writes no sidecar has one built for it
(2026-09-10): the number is admitted, with the delivery's api credentials and **no cloud
password**, because the built file cannot know one. When the registrator's own ``.json``
arrives later — with the password — it was shelved as an orphan, and the account went on
without it: parked in 2FA Waiting behind a seven-day reset for a password that was sitting in
quarantine.

Now the number is looked up first. The registrator's own sidecar replaces a built one and is
written onto the account; any other half for a number in stock is *already held*.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from a_pair import key_of
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import (
    Availability,
    ImportItemOutcome,
    QuarantineReason,
)
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, QuarantineItem, Task
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.schema import ensure_schema
from app.server.services import importing, inventory

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
WITH, LONE = "19998887770", "19998887771"
THE_PASSWORD = "the registrator's own cloud password"


def _forge_session(folder: Path, phone: str) -> None:
    """With a key of its own, as real sessions have: two files with one key are one session."""
    path = folder / f"{phone}.session"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute("INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (key_of(phone),))
    con.commit()
    con.close()


def _sidecar(folder: Path, phone: str, **over) -> None:
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR, **over}))


@pytest.fixture
def stock(tmp_path):
    """One number with its own sidecar, and one the registrator wrote none for — admitted
    with a sidecar built from the delivery (`Sidecar rebuilt on import`)."""
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    first = tmp_path / "first"
    first.mkdir()
    _forge_session(first, WITH)
    _sidecar(first, WITH)
    _forge_session(first, LONE)
    _import(first)
    with session_scope() as session:
        lone = session.scalar(select(Account).where(Account.phone == LONE))
        assert lone is not None and "Sidecar rebuilt on import" in (lone.notes or "")
        assert lone.twofa_password_enc is None
    yield tmp_path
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


def _late(tmp_path: Path, name: str = "late") -> Path:
    folder = tmp_path / name
    folder.mkdir()
    return folder


def _item(import_id: int, phone: str) -> ImportItem:
    with session_scope() as session:
        item = session.scalar(
            select(ImportItem).where(ImportItem.import_id == import_id, ImportItem.phone == phone)
        )
        session.expunge(item)
        return item


def _orphans(phone: str) -> list[QuarantineReason]:
    with session_scope() as session:
        return [
            row.reason
            for row in session.scalars(select(QuarantineItem).where(QuarantineItem.phone == phone))
            if row.reason in (QuarantineReason.ORPHAN_SIDECAR, QuarantineReason.ORPHAN_SESSION)
        ]


def _account(phone: str) -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        session.expunge(account)
        return account


# ------------------------------------------------------------------ the registrator's own sidecar, late


def test_the_registrators_own_sidecar_is_not_shelved_as_an_orphan(stock):
    late = _late(stock)
    _sidecar(late, LONE, twoFA=THE_PASSWORD)

    run = _import(late)

    assert _orphans(LONE) == [], "it is waiting in quarantine for a session we already hold"
    assert _item(run, LONE).outcome is ImportItemOutcome.RESOLVED


def test_its_password_reaches_the_account(stock):
    """The review's sentence: *loses its password*."""
    late = _late(stock)
    _sidecar(late, LONE, twoFA=THE_PASSWORD)

    _import(late)

    account = _account(LONE)
    assert account.twofa_present is True
    held = secret_box.decrypt(
        account.twofa_password_enc, table="accounts", column="twofa", row=LONE
    )
    assert held is not None and held.decode() == THE_PASSWORD
    assert not account.cloud_password_gap, "still parked for a password that is now here"


def test_the_built_sidecar_is_replaced_and_the_row_stops_saying_it_was_built(stock):
    late = _late(stock)
    _sidecar(late, LONE, twoFA=THE_PASSWORD, device="Pixel 8")

    _import(late)

    stored = json.loads(Vault().sidecar_path(LONE).read_text(encoding="utf-8"))
    assert importing.REBUILT_MARK not in stored
    assert stored["device"] == "Pixel 8"
    account = _account(LONE)
    assert "Sidecar rebuilt on import" not in (account.notes or "")
    assert "own sidecar" in (account.notes or "")
    assert account.device_fingerprint, "the device the session was made on is still unknown"


def test_the_account_is_asked_again_with_the_password_in_hand(stock):
    """It may be sitting in 2FA Waiting for exactly this. The run that brought the sidecar
    asks Telegram again, the way it asks about everything else it took."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == LONE))
        account.twofa_present = True  # what verification found, and could not answer
        inventory.set_availability(
            session, account, Availability.LOCKED_2FA, reason="cloud password", actor="worker"
        )
    late = _late(stock)
    _sidecar(late, LONE, twoFA=THE_PASSWORD)

    run = _import(late, verify=True)

    account = _account(LONE)
    assert account.availability is Availability.UNVERIFIED
    assert account.import_id == run
    with session_scope() as session:
        asked = [
            task.payload.get("phone")
            for task in session.scalars(select(Task).where(Task.kind == "verify_account"))
        ]
    assert asked == [LONE]


# ------------------------------------------------------------------ any other half


def test_a_lone_sidecar_for_a_number_with_its_own_sidecar_is_already_held(stock):
    late = _late(stock)
    _sidecar(late, WITH, twoFA="something else")

    run = _import(late)

    assert _item(run, WITH).outcome is ImportItemOutcome.DUPLICATE
    assert _orphans(WITH) == []
    assert _account(WITH).twofa_password_enc is None, "a real sidecar was overwritten"


def test_a_lone_session_for_a_number_in_stock_is_already_held(stock):
    late = _late(stock)
    _forge_session(late, WITH)

    run = _import(late)

    assert _item(run, WITH).outcome is ImportItemOutcome.DUPLICATE
    assert _orphans(WITH) == []


def test_a_sold_number_is_not_rewritten_by_a_late_sidecar(stock):
    """The ledger's row. Whatever arrives for it afterwards, it stays as it was sold."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == LONE))
        account.availability = Availability.SOLD
    late = _late(stock)
    _sidecar(late, LONE, twoFA=THE_PASSWORD)

    run = _import(late)

    assert _item(run, LONE).outcome is ImportItemOutcome.DUPLICATE
    assert _account(LONE).twofa_password_enc is None
    assert importing.REBUILT_MARK in json.loads(Vault().sidecar_path(LONE).read_text("utf-8"))


# ------------------------------------------------------------------ what must stay as it was


def test_half_a_pair_for_a_number_nobody_holds_still_waits_for_the_other_half(stock):
    late = _late(stock)
    _sidecar(late, "19998887799")

    run = _import(late)

    assert _item(run, "19998887799").outcome is ImportItemOutcome.QUARANTINED
    assert _orphans("19998887799") == [QuarantineReason.ORPHAN_SIDECAR]


def test_half_a_pair_for_a_dead_number_still_waits_for_the_other_half(stock):
    """A dead number is one a fresh pair may replace (**D69**), so its fresh half is kept to
    be completed, not turned away as already held."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == WITH))
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="AUTH_KEY_UNREGISTERED",
            actor="worker",
        )
    late = _late(stock)
    _sidecar(late, WITH)

    run = _import(late)

    assert _item(run, WITH).outcome is ImportItemOutcome.QUARANTINED
    assert _orphans(WITH) == [QuarantineReason.ORPHAN_SIDECAR]
