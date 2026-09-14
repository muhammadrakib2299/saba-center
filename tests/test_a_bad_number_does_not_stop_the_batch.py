"""A bad number is not a bad machine (§223, **D82**).

**Reported** 2026-09-15: *"right now maybe when get 2 failed the selling automatically stop, but
I need don't be stop need to complte full workflow … must be the automatically workflows handle
500 accounts selling workflows at a time perfectly"*.

The rule it hit is **D70**'s, and D70 is right about what it was written for. Two errors in a
row stopped the run, because *"one account's exit can be down; two in a row is the seller's
connection or the buyer"*. That reasoning is sound about the **machine** and wrong about the
**stock**: everything that fails before the first message is about the number itself — a session
Telegram no longer registers, an exit that will not carry a sign-in, other devices that would
not go — and this installation holds **1,064 dead accounts**. Two of those next to each other in
a batch is the ordinary case, not a signal. A run over 500 numbers stopped on the first such
pair with 498 left unoffered, and the row read *"stopped after two consecutive errors"*.

So the count is split by **whose fault it was**. `OfferOutcome.account_fault` marks the four
pre-contact failures as the number's; the two-in-a-row rule counts only what is left; and the
stock gets its own rope at `CONSECUTIVE_ACCOUNT_FAULTS`, which is where "every number is
failing" stops being bad stock and starts being a dead proxy pool or a locked vault.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, OfferState, RunState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from app.server.services.importing import Importer
from tests.conftest import make_pair, safe_mode_off
from tests.conftest import script as _script

DEAD_ONE = "963992400915"  # Syrian
DEAD_TWO = "963992400916"
GOOD = "963992400917"

pytestmark = pytest.mark.asyncio


def _account(tmp_path, phone: str, iso: str = "sy") -> None:
    source = tmp_path / f"pair-{phone}"
    make_pair(source, phone, reg_country=iso)
    Importer().run(source)
    with session_scope() as session:
        inventory.record_verification(
            session,
            inventory.get_account(session, phone),
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )


def _allow_live() -> None:
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True


def _token(phones: list[str]) -> str:
    with session_scope() as session:
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return token


def _dial_fails_for(selling_world, monkeypatch, phones: set[str]) -> None:
    """What a dead session looks like from inside the loop: the account will not connect."""
    original = selling_world.account_session

    async def flaky(credential):
        if credential.phone in phones:
            raise RuntimeError("SOCKS5 connect timed out")
        return await original(credential)

    monkeypatch.setattr(selling_world, "account_session", flaky)


async def test_two_dead_numbers_in_a_row_no_longer_stop_the_batch(
    selling_world, tmp_path, monkeypatch
) -> None:
    """The reported fault, as small as it goes: two bad numbers, then a good one."""
    safe_mode_off(monkeypatch)
    for phone in (DEAD_ONE, DEAD_TWO, GOOD):
        _account(tmp_path, phone)
    _allow_live()
    _script(selling_world, f"\U0001f389 Congrats +{GOOD} Add 1$")
    _dial_fails_for(selling_world, monkeypatch, {DEAD_ONE, DEAD_TWO})

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[DEAD_ONE, DEAD_TWO, GOOD],
        dry_run=False,
        confirm_token=_token([DEAD_ONE, DEAD_TWO, GOOD]),
    )

    assert outcome.stop_reason == "completed", "the batch finished"
    assert len(outcome.offers) == 3, "the third number was reached"
    first, second, third = outcome.offers
    assert first.error and first.account_fault, "the number's fault, and named as such"
    assert second.error and second.account_fault
    assert third.verdict is Verdict.SOLD
    with session_scope() as session:
        assert session.scalar(select(SellRun)).state is RunState.COMPLETED
        for phone in (DEAD_ONE, DEAD_TWO):
            offer = session.scalar(select(Offer).where(Offer.account_phone == phone))
            assert offer.state is OfferState.ABORTED, "B6's count is untouched"
            assert inventory.get_account(session, phone).availability is Availability.SELLABLE


async def test_every_number_failing_still_stops_the_run(
    selling_world, tmp_path, monkeypatch
) -> None:
    """The rope. Skipping a bad number is not the same as walking 500 into a dead proxy pool.

    The threshold is lowered here rather than staged with twenty-one accounts: what is being
    tested is that the rope exists and says where to look, not the number on it.
    """
    safe_mode_off(monkeypatch)
    monkeypatch.setattr(selling, "CONSECUTIVE_ACCOUNT_FAULTS", 2)
    for phone in (DEAD_ONE, DEAD_TWO, GOOD):
        _account(tmp_path, phone)
    _allow_live()
    _dial_fails_for(selling_world, monkeypatch, {DEAD_ONE, DEAD_TWO, GOOD})

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[DEAD_ONE, DEAD_TWO, GOOD],
        dry_run=False,
        confirm_token=_token([DEAD_ONE, DEAD_TWO, GOOD]),
    )

    assert outcome.stop_reason == "stock"
    assert len(outcome.offers) == 2, "it stopped rather than spending the third"
    with session_scope() as session:
        assert session.scalar(select(SellRun)).stop_reason == "stock"


async def test_one_good_number_resets_the_count(selling_world, tmp_path, monkeypatch) -> None:
    """*In a row* means in a row. A sale between two failures is the machine working."""
    safe_mode_off(monkeypatch)
    monkeypatch.setattr(selling, "CONSECUTIVE_ACCOUNT_FAULTS", 2)
    for phone in (DEAD_ONE, GOOD, DEAD_TWO):
        _account(tmp_path, phone)
    _allow_live()
    _script(selling_world, f"\U0001f389 Congrats +{GOOD} Add 1$")
    _dial_fails_for(selling_world, monkeypatch, {DEAD_ONE, DEAD_TWO})

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[DEAD_ONE, GOOD, DEAD_TWO],
        dry_run=False,
        confirm_token=_token([DEAD_ONE, GOOD, DEAD_TWO]),
    )

    assert outcome.stop_reason == "completed"
    assert len(outcome.offers) == 3
