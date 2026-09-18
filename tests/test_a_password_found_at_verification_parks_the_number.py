"""A cloud password found on the dial that proved the account signs in parks the number (D84).

**Found 2026-09-15**, reading the laptop's own database. Verification has asked Telegram
``has_cloud_password`` on every alive dial since **D59** and written the answer to
``twofa_present`` — and nothing else. The availability came from the dial's own outcome, and
for a session that arrives already signed in that outcome is always ``alive``: Telethon's
``SessionPasswordNeededError`` (the ``NEEDS_2FA`` outcome the tests had been written against)
is a *sign-in* error that ``get_me()`` never raises. Measured: **2,789** verifications, **0**
``needs_2fa`` results, and **29** accounts whose flag Telegram set — every one of them filed
``sellable``, where the hourly reset sweep (``locked_2fa`` only) never saw them, the 2FA
Waiting tab never listed them, and a run offered them. Five were discovered by TG GET
refusing the offer, then reset by hand.

So the tests here use the shape that actually happens — ``ALIVE`` plus Telegram's *yes* —
and pin what the app owes at that moment: the row goes to ``locked_2fa``, says so, and the
reset starts without a person. The ``NEEDS_2FA`` tests elsewhere still pass; they describe a
path the fake can take and production does not.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.services import (
    app_settings,
    cloud_password,
    consistency,
    inventory,
    selling,
    verification,
)
from app.server.services import buyers as buyers_service
from app.server.services.importing import scan_status
from tests.conftest import SELL_PHONE


def _account(phone: str = SELL_PHONE) -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _reset_tasks(phone: str = SELL_PHONE) -> list[Task]:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        rows = session.scalars(
            select(Task).where(Task.kind == "reset_cloud_password", Task.account_id == account.id)
        ).all()
        for row in rows:
            session.expunge(row)
        return rows


def _switch(on: bool) -> None:
    with session_scope() as session:
        app_settings.set_value(session, "clear_cloud_passwords_automatically", on, actor="test")


def _telegram_says(world, *, password: bool | None) -> None:
    state = world.accounts[SELL_PHONE]
    state.outcome = VerifyOutcome.ALIVE
    state.cloud_password = password


# ------------------------------------------------------------------ the real shape


@pytest.mark.asyncio
async def test_a_password_telegram_names_parks_the_number_and_starts_the_reset(
    selling_world,
) -> None:
    """The shape production actually produces: alive, and *yes* to the direct question."""
    _telegram_says(selling_world, password=True)
    assert _account().availability is Availability.SELLABLE, "the fixture's starting state"

    report = await verification.verify_account(SELL_PHONE)

    assert report.outcome == "alive", "the dial's own verdict is unchanged"
    assert report.availability == "locked_2fa"
    account = _account()
    assert account.twofa_present is True
    assert account.availability is Availability.LOCKED_2FA
    assert account.liveness.value == "alive"
    assert account.notes and "Cloud password: found at verification; reset queued" in account.notes
    tasks = _reset_tasks()
    assert len(tasks) == 1 and tasks[0].state is TaskState.PENDING
    assert tasks[0].payload["reason"] == "found at verification"
    with session_scope() as session:
        actions = [e.action for e in session.scalars(select(AuditEvent))]
    assert "account.cloud_password_found" in actions


@pytest.mark.asyncio
async def test_the_switch_off_still_parks_but_starts_nothing(selling_world) -> None:
    """Where the number *is* is a fact; whether the app acts on it is the operator's switch."""
    _switch(False)
    _telegram_says(selling_world, password=True)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.availability is Availability.LOCKED_2FA
    assert _reset_tasks() == []
    assert "the automatic reset is switched off" in (account.notes or "")


@pytest.mark.asyncio
async def test_a_password_we_hold_is_not_this_problem(selling_world) -> None:
    """**R2** is about a password *nobody here has*. One the sidecar delivered signs the
    account in for a buyer, so the number stays stock."""
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).twofa_password_enc = b"sealed"
    _telegram_says(selling_world, password=True)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.twofa_present is True
    assert account.availability is Availability.SELLABLE
    assert _reset_tasks() == []


@pytest.mark.asyncio
async def test_telegram_saying_no_overrides_a_sidecar_that_said_yes(selling_world) -> None:
    """§233 believes `twofa_protected` before the dial; Telegram's own answer wins after it."""
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).twofa_present = True
    _telegram_says(selling_world, password=False)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.twofa_present is False
    assert account.availability is Availability.SELLABLE
    assert _reset_tasks() == []


@pytest.mark.asyncio
async def test_the_sidecar_is_believed_when_telegram_will_not_say(selling_world) -> None:
    """A registrator that wrote `twofa_protected` is not overruled by a call that failed."""
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).twofa_present = True
    _telegram_says(selling_world, password=None)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.twofa_present is True
    assert account.availability is Availability.LOCKED_2FA
    assert len(_reset_tasks()) == 1


# ---------------------------------------------- a mislabelled wall that proves alive


@pytest.mark.asyncio
async def test_a_wall_session_that_proves_alive_is_no_longer_a_wall(selling_world) -> None:
    """A file the registrator marked `session_dead`/`wall_only` imports as `twofa_wall`. If
    Telegram then proves the session *does* sign in and carries a password nobody here holds,
    the wall label was wrong — the number is a recoverable-2FA gap, not an unrecoverable wall.

    Clearing the flag on Telegram's own word (the authority, exactly as for `twofa_present`)
    lets the ordinary gap routing send it to 2FA Waiting and start the reset. Without the
    clear, `cloud_password_gap` excludes `twofa_wall`, so the number would land `sellable`
    behind a password a buyer refuses mid-sale — never 2FA Waiting, never a reset (§240/D84)."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_wall = True
        account.twofa_present = True  # the registrator's "protected" word
    _telegram_says(selling_world, password=True)

    report = await verification.verify_account(SELL_PHONE)

    assert report.availability == "locked_2fa"
    account = _account()
    assert account.twofa_wall is False, "a live sign-in disproves 'never signed in'"
    assert account.availability is Availability.LOCKED_2FA
    assert account.twofa_present is True
    assert len(_reset_tasks()) == 1, "the recoverable path now runs for it"


@pytest.mark.asyncio
async def test_a_wall_session_that_verifies_dead_stays_a_wall(selling_world) -> None:
    """The common case, and the guard on the test above: a genuine wall session was never
    signed in, so it answers `dead` — the flag is untouched and the number lands in Dead,
    never 2FA Waiting, and no reset is queued (a reset needs a signed-in session)."""
    selling_world.set_account(SELL_PHONE, outcome=VerifyOutcome.DEAD)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).twofa_wall = True

    report = await verification.verify_account(SELL_PHONE)

    assert report.outcome == "dead"
    account = _account()
    assert account.twofa_wall is True, "a dead dial does not clear the wall"
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.DEAD
    assert _reset_tasks() == []


@pytest.mark.asyncio
async def test_a_held_account_stays_held(selling_world) -> None:
    """Holding is the operator's decision and outranks what the dial learned; the Ready
    column's *no cloud password* pill still says it."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        inventory.set_availability(session, account, Availability.HELD, reason="mine", actor="t")
    _telegram_says(selling_world, password=True)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.availability is Availability.HELD
    assert account.twofa_present is True
    assert _reset_tasks() == []


@pytest.mark.asyncio
async def test_a_number_already_waiting_on_its_reset_is_left_waiting(selling_world) -> None:
    """The fate rule keeps a *Waiting* row where it is; verifying it again must not start a
    second timer at Telegram or write a second line on the row."""
    until = utcnow() + timedelta(days=6)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        cloud_password.park(session, account, until, actor="test")
    before = _account()
    _telegram_says(selling_world, password=True)

    await verification.verify_account(SELL_PHONE)

    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_until == before.waiting_until
    assert account.notes == before.notes
    assert _reset_tasks() == []


@pytest.mark.asyncio
async def test_asking_a_parked_number_again_is_quiet(selling_world) -> None:
    _telegram_says(selling_world, password=True)
    await verification.verify_account(SELL_PHONE)
    once = _account()
    assert once.availability is Availability.LOCKED_2FA

    await verification.verify_account(SELL_PHONE)

    twice = _account()
    assert twice.availability is Availability.LOCKED_2FA
    assert twice.notes == once.notes, "one line, not one per dial"
    assert len(_reset_tasks()) == 1, "one open reset per account, however often it is asked"


# -------------------------------------------------------------- the import's report


@pytest.mark.asyncio
async def test_the_health_scan_files_it_under_cloud_password_not_sellable(selling_world) -> None:
    """The Imports page's Health scan bucketed by the dial's verdict, so a parked number
    read *alive · sellable* and the *cloud password* bucket had never once been non-zero."""
    _telegram_says(selling_world, password=True)
    await verification.verify_account(SELL_PHONE)

    with session_scope() as session:
        import_id = inventory.get_account(session, SELL_PHONE).import_id
        assert import_id is not None
        scan = scan_status(session, import_id)

    assert scan["outcomes"] == {"needs_2fa": 1}
    assert scan["sellable"] == 0
    assert scan["availability"] == {"locked_2fa": 1}
    assert scan["done"] is True


# ------------------------------------------------------------------ the sweep


def test_the_hourly_sweep_parks_a_sellable_number_with_the_gap(selling_world) -> None:
    """Belt and braces: whatever writes `sellable` with the flag, the sweep moves it."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        account.twofa_password_enc = None

    with session_scope() as session:
        report = cloud_password.sweep(session)

    assert report["parked"] == [SELL_PHONE]
    assert report["queued"] == [SELL_PHONE], "and its reset is started in the same pass"
    account = _account()
    assert account.availability is Availability.LOCKED_2FA
    assert "moved to 2FA Waiting" in (account.notes or "")

    with session_scope() as session:
        again = cloud_password.sweep(session)
    assert again["parked"] == [] and again["queued"] == []


def test_the_sweep_parks_even_when_the_reset_is_switched_off(selling_world) -> None:
    _switch(False)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True

    with session_scope() as session:
        report = cloud_password.sweep(session)

    assert report["parked"] == [SELL_PHONE]
    assert report["queued"] == [] and report["skipped"] == "switched off"
    assert _account().availability is Availability.LOCKED_2FA


# ------------------------------------------------------------------ the run


def test_a_run_refuses_the_gap_for_every_buyer(selling_world) -> None:
    """The pre-flight stop was gated on `buyer.requires_2fa_password`, which no seed ever
    set: **0** for all four buyers on the laptop, so it never fired and five offers were
    spent learning what the row already said. A password nobody holds is a stop for any
    buyer — every one on record has asked for it."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        buyer = buyers_service.get_buyer(session, "tglion")
        assert buyer.requires_2fa_password is False, "the seeded default, deliberately"

        check = selling.preflight(session, account, buyer)
        assert check.ok is False
        assert check.verdict is selling.Verdict.NEEDS_2FA

        taken, skipped = selling.eligible(session, buyer, [SELL_PHONE])
    assert taken == []
    assert [(phone, reason.kind) for phone, reason in skipped] == [(SELL_PHONE, "twofa_gap")]


# ------------------------------------------------------------- the nightly pass


def test_the_nightly_pass_names_a_sellable_number_with_the_gap(selling_world) -> None:
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).twofa_present = True

    with session_scope() as session:
        report = consistency.sweep(session)

    keys = {finding["key"]: finding for finding in report["findings"]}
    assert "sellable_with_a_password_nobody_holds" in keys
    assert keys["sellable_with_a_password_nobody_holds"]["count"] == 1
