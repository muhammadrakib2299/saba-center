"""A number that comes back from its reset comes back clean, and says so on its row.

The operator asked for the whole 2FA path to run itself: a number Telegram wants a cloud
password for should land in *2FA Waiting*, clear its own data, get its password reset, and
walk back into sellable stock with nothing clicked.

Everything but the clearing was already §222's. This is the clearing, and the two sentences
that explain it on the row.

**The clear runs on Telegram's *ok*, not on arrival.** Asked which, the operator chose the
end of the path: an account only waiting out its seven days may still be refused, or filed
as frozen, and clearing photos, contacts and chats is not something to spend on a number
that never comes back. On the *ok* the account is about to be offered, so the clear is the
last step before it goes out — and it is the same `scrubbing.queue` the drawer's button
uses, so it dedupes, audits and guards exactly as a clear asked for by hand does.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.services import cloud_password, inventory, possession
from tests.conftest import SELL_PHONE


def _account(phone: str = SELL_PHONE):
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _lock(phone: str = SELL_PHONE) -> None:
    """What a TG GET *needs_2fa* verdict leaves behind: a password flag and a locked row."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        account.twofa_present = True
        account.twofa_password_enc = None
        account.availability = Availability.LOCKED_2FA


def _kinds() -> list[str]:
    with session_scope() as session:
        return [task.kind for task in session.scalars(select(Task))]


async def _reset_through_to_ok(selling_world) -> None:
    """The whole path: lock, ask, wait out the seven days, ask again and be told *ok*."""
    _lock()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).waiting_until = utcnow() - timedelta(minutes=1)
    state.reset_until = datetime.now(UTC) - timedelta(minutes=1)
    with session_scope() as session:
        possession.sweep(session)

    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="the seven days are up")


@pytest.mark.asyncio
async def test_an_ok_queues_a_clear_before_the_account_goes_back_on_sale(selling_world) -> None:
    await _reset_through_to_ok(selling_world)

    account = _account()
    assert account.availability is Availability.SELLABLE
    kinds = _kinds()
    assert "scrub_account" in kinds, "a number about to be offered goes out cleared"
    assert "verify_account" in kinds, "and re-proved, as it always was"


@pytest.mark.asyncio
async def test_a_number_still_waiting_out_its_seven_days_is_not_cleared(selling_world) -> None:
    """The half of the decision that says *not yet*.

    A parked account may still be refused, or filed as frozen by the next attempt. Clearing
    photos, contacts and chats is not reversible, so it is not spent on a number that has not
    come back yet.
    """
    _lock()
    selling_world.accounts[SELL_PHONE].cloud_password = True

    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    assert result["state"] == "wait"
    assert _account().disposition is AccountDisposition.WAITING
    assert "scrub_account" not in _kinds(), "nothing is cleared while Telegram still has it"


@pytest.mark.asyncio
async def test_the_row_says_what_the_reset_did_without_anyone_opening_a_task(
    selling_world,
) -> None:
    """The note the operator asked for, on both ends of the path.

    The selling path has written its buyers' own sentences onto the row since §158. The reset
    path wrote nothing at all: an account moved from *Active Stock* to *2FA Waiting* and back
    with the whole story in the audit trail and the task table, neither of which is a column
    on the Inventory page.
    """
    _lock()
    selling_world.accounts[SELL_PHONE].cloud_password = True

    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    parked = _account().notes or ""
    assert "cloud password" in parked.lower(), parked
    assert "Z —" in parked, "dated, in the shape every other note on this row uses"

    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).waiting_until = utcnow() - timedelta(minutes=1)
    selling_world.accounts[SELL_PHONE].reset_until = datetime.now(UTC) - timedelta(minutes=1)
    with session_scope() as session:
        possession.sweep(session)
    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="the seven days are up")

    done = _account().notes or ""
    assert done.startswith(parked), "a note is appended, never overwritten"
    assert done.count("Z —") >= 2, "the wait and the release are two lines, not one"
