"""A run refuses a chat buyer it has no script for, and the refusal costs the account nothing.

`DialogueInterpreter.run` walks ``buyer.dialogue or []``. An empty script is not an error
anywhere in that path: the loop iterates zero times, the reply is ``""``, and the classifier is
handed nothing to classify. What survives is the *offer row* — and **B6** blocks a second offer
of the same number to the same buyer for ever after, so each account would spend its one chance
at that buyer on a conversation that never happened.

**A mini-app buyer is exempt.** NewOne Receiver sells through a Telegram mini app rather than a
chat, so it is seeded with no dialogue on purpose (**D20**); its sell flow is driven over the
buyer's own HTTP backend, not a script. Pre-flight therefore refuses a *chat* buyer with no
dialogue and lets a mini-app buyer through to its real gates.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, OfferState, Transport, Verdict
from app.server.infra.db import session_scope
from app.server.infra.miniapp import set_miniapp
from app.server.infra.miniapp.fake import FakeMiniAppGateway
from app.server.infra.models import Buyer, Offer
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling
from tests.conftest import SELL_PHONE


def _newone(session):
    """The seeded mini-app buyer: live, active, and scriptless by design."""
    return buyers_service.get_buyer(session, "newone")


def test_the_seeded_mini_app_buyer_really_has_no_script(selling_world) -> None:
    """If this ever gains a dialogue the guard below stops meaning anything."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = _newone(session)
        assert buyer.transport == "mini_app"
        assert not (buyer.dialogue or []), "NewOne is a mini app; it has no chat script"
        assert buyer.expects_otp is False


def test_preflight_refuses_a_chat_buyer_with_no_dialogue(selling_world) -> None:
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        scriptless = Buyer(
            key="scriptless",
            display_name="Scriptless",
            bot_handle="@scriptless_bot",
            peer_id=1111111111,
            transport=Transport.BOT_CHAT,
            active=True,
            live_runs_enabled=True,
        )
        session.add(scriptless)
        session.flush()
        account = inventory.get_account(session, SELL_PHONE)

        check = selling.preflight(session, account, scriptless, dry_run=False)

    assert check.ok is False
    assert check.verdict is Verdict.FAILED
    # The operator is told what to do instead, not just that it stopped.
    assert "no selling script" in check.detail
    assert "by hand" in check.detail


def test_preflight_does_not_refuse_a_mini_app_buyer_for_no_script(selling_world) -> None:
    """The mini-app buyer has no chat script by design; its real gates are elsewhere."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = _newone(session)
        account = inventory.get_account(session, SELL_PHONE)

        check = selling.preflight(session, account, buyer, dry_run=False)

    assert check.ok is True


def test_a_buyer_with_a_script_still_passes(selling_world) -> None:
    """The guard is about the empty script and nothing else."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "tglion")
        assert buyer.dialogue, "TG-Lion is scripted; this test is meaningless without that"
        account = inventory.get_account(session, SELL_PHONE)

        assert selling.preflight(session, account, buyer, dry_run=False).ok is True


@pytest.mark.asyncio
async def test_a_live_run_was_already_refused_at_the_gate(selling_world) -> None:
    """The live gate is the buyer's settlement switch, not its script.

    `run_offers` refuses any buyer that does not support automated settlement before it writes
    a single row. NewOne is that buyer until the operator flips the switch after a reviewed
    rehearsal. If this gate ever moves, the assertion below fails and says so.

    The refusal is matched on *the switch*, not on the word "mini-app". It read
    ``is a mini-app buyer: settlement is manual in v1 (D20)`` — a property of the transport
    and a release, neither of which an operator can act on, and both of which went stale the
    moment the flag became theirs to set. The switch now has a handle on the Buyers page, so
    the sentence names it.
    """
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = _newone(session)
        selling.seed_markers(session, buyer)
        # The operator's own installation has this on, so the live-runs gate is not what stops
        # a run here — the mini-app gate is.
        buyer.live_runs_enabled = True
        session.flush()

    with pytest.raises(ConflictError, match="settle by hand"):
        await selling.run_offers(buyer_key="newone", phones=[SELL_PHONE], dry_run=False)

    with session_scope() as session:
        assert not list(session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)))
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE


@pytest.mark.asyncio
async def test_a_dry_run_rehearses_the_mini_app_door_and_stops_before_the_number(
    selling_world,
) -> None:
    """A dry run skips the live gates, and now rehearses the mini-app flow for real.

    It proves the seller account can open the buyer's app and that the door is open, then
    stops **before** `send-code` — the same rule the chat dialogue keeps, where the opener
    goes out and the number does not. The account is untouched and the offer is rehearsed.
    """
    set_miniapp(FakeMiniAppGateway())

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        selling.seed_markers(session, _newone(session))

    outcome = await selling.run_offers(buyer_key="newone", phones=[SELL_PHONE], dry_run=True)
    assert outcome.offers[0].verdict is Verdict.REHEARSED

    with session_scope() as session:
        rows = list(session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)))
        assert len(rows) == 1
        assert rows[0].state is OfferState.SETTLED, "a rehearsal that ran its course is settled"
        assert rows[0].verdict is Verdict.REHEARSED

        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE, "the account was never offered"
