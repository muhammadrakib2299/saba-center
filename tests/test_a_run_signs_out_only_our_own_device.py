"""A run signs out our device, and nobody else's (§227).

**Asked**, 2026-09-15: *"if any accounts have multidevice login, that's means shared accounts,
then when user sell the account with automatically selling workflows, that time our system
logout from that account only from our device, don't be try from others device signout … but one
things keep in mind must be signout and delete from our side."*

This is a deliberate narrowing of **D57**, and only for the automated path. The reasoning, so a
future reader does not "fix" it back:

* The drawer does the same thing with a person watching **one** number. A run does it unattended,
  in a loop, over as many as 500.
* What D57 avoids is a buyer's refusal (**B7b**) — the offer is spent, nothing is paid, and the
  number is still ours. **That is recoverable.** Signing out somebody else's session is not.
* This installation already sets `offer_shared_accounts`, which says the operator would rather
  hand a shared number over and take the refusal than wait a day for it.

What is **not** optional, and is what the last sentence of the instruction asks for: our own
session is signed out and our copy destroyed at settlement, through settlement's one door.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.services import app_settings, possession, selling, settlement
from app.server.services import buyers as buyers_service
from tests.conftest import SELL_PHONE as PHONE
from tests.conftest import safe_mode_off
from tests.conftest import script as _script

pytestmark = pytest.mark.asyncio


def _shared(others: int = 2) -> None:
    """An account somebody else is still signed into — the shape this is all about."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        account.availability = Availability.SELLABLE
        account.liveness = Liveness.ALIVE
        account.other_sessions = others


def _allow_live() -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        buyer.live_runs_enabled = True
        buyer.requires_sign_out = True


def _token(phones: list[str]) -> str:
    with session_scope() as session:
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return token


async def _run(selling_world) -> object:
    return await selling.run_offers(
        buyer_key="tglion",
        phones=[PHONE],
        dry_run=False,
        confirm_token=_token([PHONE]),
    )


async def test_a_run_does_not_touch_the_other_devices(selling_world, monkeypatch) -> None:
    safe_mode_off(monkeypatch)
    _shared()
    _allow_live()
    selling_world.accounts[PHONE].other_authorizations = [
        "Xiaomi Pad 5 / Telegram Android / 1.2.3.4"
    ]
    _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")

    outcome = await _run(selling_world)

    assert outcome.offers[0].verdict is Verdict.SOLD, "the number still went over"
    assert ("end_other_sessions", PHONE) not in selling_world.calls


async def test_our_own_session_is_still_signed_out_and_destroyed(
    selling_world, monkeypatch
) -> None:
    """The half of the instruction that is not optional: *"must be signout and delete from our
    side"*. That is settlement's one door, and nothing here goes near it."""
    safe_mode_off(monkeypatch)
    _shared()
    _allow_live()
    _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")

    await _run(selling_world)

    assert selling_world.logged_out == [PHONE], "our device, signed out at settlement"
    with session_scope() as session:
        assert (
            session.scalar(select(Account).where(Account.phone == PHONE)).availability
            is Availability.SOLD
        )


async def test_the_operator_can_turn_it_back_on(selling_world, monkeypatch) -> None:
    """Reversible from Site Settings, and the run behaves exactly as it did before when it is."""
    safe_mode_off(monkeypatch)
    _shared()
    _allow_live()
    with session_scope() as session:
        app_settings.set_value(session, "sign_out_other_devices_during_runs", True, actor="test")
    selling_world.accounts[PHONE].other_authorizations = [
        "Xiaomi Pad 5 / Telegram Android / 1.2.3.4"
    ]
    _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")

    await _run(selling_world)

    assert ("end_other_sessions", PHONE) in selling_world.calls


async def test_the_drawer_and_the_sweep_are_not_affected() -> None:
    """`policy_on()` still governs the paths a person is watching. Two questions, two answers."""
    assert possession.policy_on() is True
    assert possession.clear_others_during_runs() is False
