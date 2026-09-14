"""The cloud-password path runs itself, end to end (§222, D59).

**Asked** 2026-09-15: *"complete 2Fa full workflows process atomatically come to in Active
stock"*, and *"automatically go in 2FA waiting table page"*.

Every part of that path already existed except the first one. Telegram's date parked the
account, `possession.sweep` asked again on the day, an *ok* put it back sellable and queued a
re-verification — but **nothing started it**. An account that verification had just found a
password on sat in ``locked_2fa`` until a person opened its drawer and clicked, which on the
operator's own machine meant five accounts that had never been started down the path at all,
and then **32 clicks across 19 accounts** once they were.

Two of those answers also had nowhere to go, which is what produced the re-clicking:

* **a frozen account raised.** There is no typed answer for it — Telethon passes the server's
  own sentence — so the task burned three attempts and died silently, the account stayed
  ``locked_2fa``, and the button looked exactly as it had before. **17 dead tasks**, one
  account clicked six times.
* **a refusal with a date did nothing but write an audit line**, leaving the account
  ``locked_2fa`` where the hourly sweep would ask again within the hour — against the very date
  Telegram had just named.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Task
from app.server.services import app_settings, cloud_password, inventory, possession
from tests.conftest import SELL_PHONE


def _account(phone: str = SELL_PHONE) -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _locked(phone: str = SELL_PHONE) -> None:
    """What a verification that found a password leaves behind: the R2 gap, and a locked row."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        account.twofa_present = True
        account.twofa_password_enc = None
        account.availability = Availability.LOCKED_2FA


def _switch(on: bool) -> None:
    with session_scope() as session:
        app_settings.set_value(session, "clear_cloud_passwords_automatically", on, actor="test")


def _finish_the_queued_reset() -> None:
    """Close the task the sweep queued, the way the worker closes one it has run.

    `queue_reset` allows one *open* reset per account, so a test that calls `reset_task`
    directly has to retire the row the sweep left behind or the next sweep correctly refuses.
    """
    with session_scope() as session:
        for task in session.scalars(
            select(Task).where(
                Task.kind == "reset_cloud_password",
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        ):
            task.state = TaskState.DONE


def _kinds() -> list[str]:
    with session_scope() as session:
        return [t.kind for t in session.scalars(select(Task))]


# --------------------------------------------------------------- the missing step


def test_the_sweep_starts_a_reset_nobody_asked_for(selling_world) -> None:
    _locked()

    with session_scope() as session:
        report = cloud_password.sweep(session)

    assert report["queued"] == [SELL_PHONE]
    assert _kinds().count("reset_cloud_password") == 1


def test_one_task_per_account_however_often_it_sweeps(selling_world) -> None:
    _locked()

    with session_scope() as session:
        cloud_password.sweep(session)
    with session_scope() as session:
        again = cloud_password.sweep(session)

    assert again["queued"] == [], "an open reset is not queued twice"
    assert _kinds().count("reset_cloud_password") == 1


def test_the_switch_turns_it_off(selling_world) -> None:
    _locked()
    _switch(False)

    with session_scope() as session:
        report = cloud_password.sweep(session)

    assert report["queued"] == []
    assert "reset_cloud_password" not in _kinds(), "a person may still click; nothing else acts"


def test_a_password_this_app_holds_is_not_this_problem(selling_world) -> None:
    """**R2** is about a password *nobody here has*. One we hold signs the account in."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        account.twofa_password_enc = b"held"
        account.availability = Availability.LOCKED_2FA

    with session_scope() as session:
        assert cloud_password.sweep(session)["queued"] == []


def test_it_leaves_sellable_stock_alone(selling_world) -> None:
    with session_scope() as session:
        assert cloud_password.sweep(session)["queued"] == []


# ------------------------------------------------------- every answer has somewhere to go


@pytest.mark.asyncio
async def test_a_frozen_account_is_filed_not_asked_again(selling_world) -> None:
    """Telegram's own verdict, filed as the fate that already means it — the same argument
    **D69** accepted for `dead` and `banned`."""
    _locked()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    state.account_frozen = True

    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    assert result["state"] == "frozen"
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert "frozen accounts" in (account.notes or ""), "in Telegram's own words"

    # And the sweep cannot pick it up again — it is no longer locked_2fa.
    with session_scope() as session:
        assert cloud_password.sweep(session)["queued"] == []


@pytest.mark.asyncio
async def test_a_refusal_with_a_date_waits_for_that_date(selling_world) -> None:
    _locked()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    state.reset_retry_at = datetime.now(UTC) + timedelta(days=3)

    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    assert result["state"] == "retry"
    account = _account()
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_kind == cloud_password.WAITING_KIND
    assert account.waiting_until is not None
    assert abs((account.waiting_until - state.reset_retry_at).total_seconds()) < 5

    # It is not asked again inside the hour, which is what the audit line alone allowed.
    with session_scope() as session:
        assert cloud_password.sweep(session)["queued"] == []
        assert possession.sweep(session)["queued"] == []


# ---------------------------------------------------------------- the whole path


@pytest.mark.asyncio
async def test_from_locked_to_active_stock_without_a_click(selling_world) -> None:
    """The operator's ask, stated once: nobody touches this account and it comes back.

    locked_2fa → the sweep starts it → Telegram's seven days → **2FA Waiting** with the date →
    the sweep asks again on the day → *ok* → **Active Stock**, re-verified.
    """
    _locked()
    selling_world.accounts[SELL_PHONE].cloud_password = True

    # 1. the step that was missing
    with session_scope() as session:
        assert cloud_password.sweep(session)["queued"] == [SELL_PHONE]

    # 2. the worker runs it, and Telegram starts its timer
    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="swept")
    _finish_the_queued_reset()  # what the worker does, and what `one open task` counts on
    parked = _account()
    assert parked.availability is Availability.QUARANTINED
    assert parked.disposition is AccountDisposition.WAITING
    assert parked.waiting_kind == cloud_password.WAITING_KIND, "it is in 2FA Waiting"
    assert parked.waiting_until is not None

    # 3. the day comes, on the row and at Telegram
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).waiting_until = utcnow() - timedelta(minutes=1)
    selling_world.accounts[SELL_PHONE].reset_until = datetime.now(UTC) - timedelta(minutes=1)
    with session_scope() as session:
        assert possession.sweep(session)["queued"] == [SELL_PHONE]

    # 4. Telegram says ok
    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="the days are up")

    assert result["state"] == "ok"
    back = _account()
    assert back.twofa_present is False
    assert back.availability is Availability.SELLABLE, "Active Stock"
    assert back.disposition is None
    assert "verify_account" in _kinds(), "and re-verified, because Telegram decides (D41)"
