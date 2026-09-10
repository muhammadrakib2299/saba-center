"""A bot that says it is down is not a bot that will ask for a login code.

Observed on 2026-09-10, on the operator's own run against TG GET, and reported with the console
open on it:

    00:00  sent   /start
    00:00  buyer  -The bot is under maintenance, please be patient..
    00:00  sent   +584249590984
           …then *Waiting for the buyer to ask*, 00:28 and counting

Three things wrong in three lines. The maintenance notice parsed as **nothing**, so the script
walked straight past it into `submit_account` and handed a number to a bot that had just said it
was not serving. The wait then ran its full length on a code request that was never coming. And
the run would have done all of it again for every number behind that one — the two-in-a-row rules
that stop a run on errors and on `blocked` do not fire on silence.

**D70.** The sentence is a buyer event of its own — the only one in
`domain/buyer_messages` that is about the *buyer* rather than about an account — read before
every per-account pattern. It ends the offer at the top of the next step, which is *before* the
number is sent, and it stops the run on the first one rather than the second: a bot under
maintenance answers every number the same way, and spending a second number to learn what the
first already said is the cost this exists to avoid.

The offer is `aborted`, so **B6**'s one-offer-per-buyer is untouched and the same accounts can be
run again once the buyer is back.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import Availability, OfferState, RunState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer, SellRun, Transcript
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from tests.conftest import SELL_PHONE, TGLION_PEER, safe_mode_off

MAINTENANCE = "-The bot is under maintenance, please be patient.."

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------- the sentence


async def test_the_sentence_is_read_as_the_buyer_being_down() -> None:
    event = parse_event(MAINTENANCE)
    assert event is not None
    assert event.kind is EventKind.UNAVAILABLE
    # It names no account, on purpose: it is not about one.
    assert event.phone == ""


async def test_ordinary_patience_is_not_maintenance() -> None:
    """Narrow on purpose. *Maintenance* is the word these bots use when they have stopped
    serving; matching "please be patient" or "busy" would let chatter end a run."""
    assert parse_event("Please be patient, your request is queued") is None


# --------------------------------------------------------------------- the run


async def _run_live(monkeypatch, phones: list[str]):
    safe_mode_off(monkeypatch)
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=token
    )


async def test_the_number_is_never_sent(selling_world, monkeypatch) -> None:
    """The whole point. Nothing left for the buyer, so nothing was spent."""
    selling_world.chat(TGLION_PEER).default_reply = [MAINTENANCE]

    await _run_live(monkeypatch, [SELL_PHONE])

    sent = [
        message.text
        for message in selling_world.chat(TGLION_PEER).messages
        if message.direction == "out"
    ]
    assert all(SELL_PHONE not in text for text in sent), (
        f"the number went to a bot that said it was down: {sent}"
    )


async def test_the_run_stops_on_the_first_one(selling_world, monkeypatch) -> None:
    """Not the second. One maintenance notice answers the whole selection."""
    other = "34600333215"
    with session_scope() as session:
        first = inventory.get_account(session, SELL_PHONE)
        session.add(
            type(first)(
                phone=other,
                liveness=first.liveness,
                availability=Availability.SELLABLE,
                country_iso=first.country_iso,
                vault_path=first.vault_path,
                device_fingerprint={},
            )
        )
    selling_world.set_account(other)
    selling_world.chat(TGLION_PEER).default_reply = [MAINTENANCE]

    outcome = await _run_live(monkeypatch, [SELL_PHONE, other])

    assert outcome.stop_reason == "buyer_unavailable"
    assert len(outcome.offers) == 1, "the second number was never offered"
    with session_scope() as session:
        run = session.get(SellRun, outcome.run_id)
        assert run is not None
        assert run.state is RunState.STOPPED
        assert run.stop_reason == "buyer_unavailable"


async def test_the_number_can_be_run_again_when_the_buyer_is_back(
    selling_world, monkeypatch
) -> None:
    """`aborted`, so **B6** does not count it as an offer — the operator does not have to tick
    *offer the one this buyer has already seen* to try again in an hour."""
    selling_world.chat(TGLION_PEER).default_reply = [MAINTENANCE]
    await _run_live(monkeypatch, [SELL_PHONE])

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == SELL_PHONE))
        assert offer is not None
        assert offer.state is OfferState.ABORTED
        assert offer.verdict is Verdict.FAILED
        assert offer.sent_at is None, "nothing reached the buyer"
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE, "still stock"

        buyer = buyers_service.get_buyer(session, "tglion")
        taken, skipped = selling.eligible(session, buyer, [SELL_PHONE])
    assert [a.phone for a in taken] == [SELL_PHONE]
    assert skipped == []


async def test_the_transcript_says_why_in_the_buyers_words(selling_world, monkeypatch) -> None:
    """An operator reading a three-line timeline needs the third line to be the reason."""
    selling_world.chat(TGLION_PEER).default_reply = [MAINTENANCE]
    await _run_live(monkeypatch, [SELL_PHONE])

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == SELL_PHONE))
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        assert transcript is not None
        text = " | ".join(str(m.get("text") or "") for m in transcript.messages)
        assert "under maintenance" in text
        assert "the number was not sent" in text
        assert "under maintenance" in (offer.error_detail or "")
