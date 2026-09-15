"""*Clear all data* over fifty rows: the row says it is happening, says what went, and the
account is read back afterwards (§237).

**Asked** 2026-09-15: *"suppose user select 50 accounts and clear all the data … user is
confused: is it actually cleared or not; also after clear all data must auto re-scan the chat
conversations of every account"*.

Until now a clear wrote to the audit trail and the account's history, and to the Note column —
the one column the operator reads — nothing; the username it emptied is not a column either. So
fifty cleared numbers looked exactly like fifty uncleared ones, the toast that had said *Clearing
50 accounts* was long gone, and the conversation rows the import's scan wrote went on listing
chats Telegram no longer had.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.infra.telegram import VerifyOutcome
from app.server.services import inventory, scrubbing
from app.server.worker import _verify_account
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}


def _account(phone: str = SELL_PHONE):
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _tasks(kind: str) -> list[Task]:
    with session_scope() as session:
        rows = session.scalars(select(Task).where(Task.kind == kind)).all()
        for row in rows:
            session.expunge(row)
        return rows


def _lived_in(world, *, chats: int = 3, photo: bool = True) -> None:
    state = world.accounts[SELL_PHONE]
    state.outcome = VerifyOutcome.ALIVE
    state.dialogs = {"private": chats, "groups": 1, "channels": 0}
    state.photo = b"jpeg" if photo else None
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.dialogs = dict(state.dialogs)
        account.has_photo = photo


# ----------------------------------------------------------------- the row says it


@pytest.mark.asyncio
async def test_the_row_says_what_was_cleared(selling_world) -> None:
    _lived_in(selling_world, chats=3)
    assert "Cleared:" not in (_account().notes or "")

    result = await scrubbing.scrub_account(SELL_PHONE, actor="test")

    assert result["ok"] is True
    account = _account()
    assert account.scrubbed_at is not None
    assert "Cleared: 1 photo(s) deleted; 3 chat(s) cleared, 1 left" in (account.notes or "")
    assert "re-reading the chats" in (account.notes or "")


@pytest.mark.asyncio
async def test_a_clear_is_appended_under_the_operators_own_note(selling_world) -> None:
    _lived_in(selling_world)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).notes = "buyer wants this one on Monday"

    await scrubbing.scrub_account(SELL_PHONE, actor="test")

    notes = _account().notes or ""
    assert notes.startswith("buyer wants this one on Monday\n"), "appended, never assigned"
    assert "Cleared:" in notes


# ------------------------------------------------------------ the account is read back


@pytest.mark.asyncio
async def test_a_clear_queues_a_re_read_with_the_chat_scan(selling_world) -> None:
    _lived_in(selling_world)

    await scrubbing.scrub_account(SELL_PHONE, actor="test")

    verifies = _tasks("verify_account")
    assert len(verifies) == 1
    assert verifies[0].payload == {"phone": SELL_PHONE, "scan_conversations": True}
    assert verifies[0].state is TaskState.PENDING


@pytest.mark.asyncio
async def test_a_held_number_is_still_read_back(selling_world) -> None:
    """The scan used to follow `sellable`; it follows *alive* now, so a held number and one
    parked behind a cloud password get their chats re-read like any other."""
    selling_world.set_account(SELL_PHONE, outcome=VerifyOutcome.ALIVE)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        inventory.set_availability(session, account, Availability.HELD, reason="mine", actor="t")

    await _verify_account({"phone": SELL_PHONE, "scan_conversations": True})

    assert _account().availability is Availability.HELD
    assert len(_tasks("conversation_scan")) == 1


@pytest.mark.asyncio
async def test_a_dead_number_is_not_dialled_twice(selling_world) -> None:
    selling_world.set_account(SELL_PHONE, outcome=VerifyOutcome.DEAD, detail="auth key gone")

    await _verify_account({"phone": SELL_PHONE, "scan_conversations": True})

    assert _tasks("conversation_scan") == []


# ------------------------------------------------------------------ the list says it


def test_the_list_says_which_rows_are_clearing(selling_world, client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )

    def row() -> dict:
        items = client.get("/api/v1/accounts", headers=CSRF).json()["items"]
        return next(item for item in items if item["phone"] == SELL_PHONE)

    assert row()["clearing"] is None

    with session_scope() as session:
        task = scrubbing.queue(session, SELL_PHONE, actor="test")
        task_id = task.id
    assert row()["clearing"] == "queued"
    assert client.get(f"/api/v1/accounts/{SELL_PHONE}", headers=CSRF).json()["clearing"] == "queued"

    with session_scope() as session:
        session.get(Task, task_id).state = TaskState.LEASED
    assert row()["clearing"] == "running"

    with session_scope() as session:
        session.get(Task, task_id).state = TaskState.DONE
    assert row()["clearing"] is None
