"""A cloud password we do not hold can be cleared (D59).

Four of the six Waiting accounts on the operator's machine were TG GET refusals for a
password the sidecar said did not exist. Verification now takes Telegram's word on whether
one stands; the reset is Telegram's own seven-day procedure from the account's signed-in
session; the account waits with the date and comes back on its own when Telegram says *ok*.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AuditEvent, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.services import cloud_password, inventory, possession, readiness, verification
from tests.conftest import SELL_PHONE

HEADERS = {"X-Requested-With": "tg-sell"}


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


def _unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


# ----------------------------------------------------------------- Telegram's word


@pytest.mark.asyncio
async def test_verification_takes_telegrams_word_on_the_password(selling_world) -> None:
    state = selling_world.accounts[SELL_PHONE]
    state.outcome = VerifyOutcome.ALIVE

    state.cloud_password = True
    await verification.verify_account(SELL_PHONE)
    assert _account().twofa_present is True

    state.cloud_password = False
    await verification.verify_account(SELL_PHONE)
    assert _account().twofa_present is False

    # When Telegram will not say, the sidecar's word stands.
    _lock()
    state.cloud_password = None
    await verification.verify_account(SELL_PHONE)
    assert _account().twofa_present is True


# ----------------------------------------------------------------- the reset


@pytest.mark.asyncio
async def test_a_reset_starts_the_timer_and_parks_the_account(selling_world) -> None:
    _lock()
    selling_world.accounts[SELL_PHONE].cloud_password = True

    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    assert result["state"] == "wait" and result["until"] is not None
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_kind == cloud_password.WAITING_KIND
    assert account.waiting_until is not None
    assert abs((account.waiting_until - (utcnow() + timedelta(days=7))).total_seconds()) < 5
    assert account.lease_owner is None, "the lease is released with the connection"
    assert ("reset_cloud_password", SELL_PHONE) in selling_world.calls


@pytest.mark.asyncio
async def test_the_sweep_asks_again_on_the_day_and_the_ok_puts_it_back(selling_world) -> None:
    _lock()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    # The day comes: on the row, and on Telegram's side.
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).waiting_until = utcnow() - timedelta(minutes=1)
    state.reset_until = datetime.now(UTC) - timedelta(minutes=1)

    with session_scope() as session:
        report = possession.sweep(session)
    assert report["queued"] == [SELL_PHONE]
    assert report["released"] == [], "only Telegram's answer puts a reset account back"
    assert _account().availability is Availability.QUARANTINED
    with session_scope() as session:
        kinds = [t.kind for t in session.scalars(select(Task))]
    assert kinds.count("reset_cloud_password") == 1
    with session_scope() as session:
        assert possession.sweep(session)["queued"] == [], "one open task per account"

    result = await cloud_password.reset_task(
        SELL_PHONE, owner="test", reason="the seven days are up"
    )

    assert result["state"] == "ok"
    account = _account()
    assert account.twofa_present is False
    assert account.availability is Availability.SELLABLE
    assert account.disposition is None and account.waiting_kind is None
    assert account.waiting_until is None
    with session_scope() as session:
        kinds = [t.kind for t in session.scalars(select(Task))]
    assert "verify_account" in kinds, "back in the pool, and re-proved"


@pytest.mark.asyncio
async def test_a_refused_reset_waits_for_the_date_it_was_given(selling_world) -> None:
    """**Rewritten by §222**, which is the point of it.

    This test used to be called *"…and changes nothing"*, and asserted that a refusal left the
    account exactly where it was. That was true and it was the fault: the account stayed
    `locked_2fa`, where the hourly sweep would ask again within the hour — against the very
    date Telegram had just named — and where the drawer's button looked as inviting as it had
    a second earlier. A refusal with a date is a wait, so it waits.

    What has not changed: the audit line, the password still standing, and nothing sold.
    """
    _lock()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    state.reset_retry_at = datetime.now(UTC) + timedelta(hours=1)

    result = await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")

    assert result["state"] == "retry"
    account = _account()
    assert account.twofa_present is True, "the password is still there"
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_kind == cloud_password.WAITING_KIND
    assert abs((account.waiting_until - state.reset_retry_at).total_seconds()) < 5
    with session_scope() as session:
        actions = [e.action for e in session.scalars(select(AuditEvent))]
    assert "account.cloud_password_reset_refused" in actions


@pytest.mark.asyncio
async def test_cancelling_puts_a_locked_account_back_to_locked(selling_world) -> None:
    _lock()
    state = selling_world.accounts[SELL_PHONE]
    state.cloud_password = True
    await cloud_password.reset_task(SELL_PHONE, owner="test", reason="test")
    assert _account().waiting_kind == cloud_password.WAITING_KIND

    await cloud_password.cancel_task(SELL_PHONE, owner="test")

    account = _account()
    assert account.availability is Availability.LOCKED_2FA
    assert account.waiting_kind is None and account.waiting_until is None
    assert state.reset_until is None
    assert ("cancel_cloud_password_reset", SELL_PHONE) in selling_world.calls


# ----------------------------------------------------------------- the routes and the words


def test_the_routes_queue_tasks_and_refuse_the_wrong_states(selling_world, client) -> None:
    _unlock(client)
    refused = client.post(f"/api/v1/accounts/{SELL_PHONE}/cloud-password/reset", headers=HEADERS)
    assert refused.status_code == 409, "no password, nothing to reset"

    _lock()
    queued = client.post(f"/api/v1/accounts/{SELL_PHONE}/cloud-password/reset", headers=HEADERS)
    assert queued.status_code == 202, queued.text
    assert queued.json()["kind"] == "reset_cloud_password"

    nothing = client.post(f"/api/v1/accounts/{SELL_PHONE}/cloud-password/cancel", headers=HEADERS)
    assert nothing.status_code == 409, "no reset is pending"

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        cloud_password.park(session, account, utcnow() + timedelta(days=7), actor="test")
    cancel = client.post(f"/api/v1/accounts/{SELL_PHONE}/cloud-password/cancel", headers=HEADERS)
    assert cancel.status_code == 202
    assert cancel.json()["kind"] == "cancel_cloud_password_reset"

    row = client.get(f"/api/v1/accounts/{SELL_PHONE}", headers=HEADERS).json()
    assert row["waiting_kind"] == "twofa_reset" and row["waiting_until"] is not None

    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = Availability.SOLD
    sold = client.post(f"/api/v1/accounts/{SELL_PHONE}/cloud-password/reset", headers=HEADERS)
    assert sold.status_code == 409


def test_readiness_says_how_to_clear_it(selling_world) -> None:
    _lock()
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        check = next(c for c in readiness.for_account(session, account).checks if c.key == "twofa")
    assert check.ok is False
    assert "reset it from the drawer" in check.detail
