"""A run refuses a buyer it has no script for, and the refusal costs the account nothing.

`DialogueInterpreter.run` walks ``buyer.dialogue or []``. An empty script is not an error
anywhere in that path: the loop iterates zero times, the reply is ``""``, and the classifier is
handed nothing to classify. What survives is the *offer row* — and **B6** blocks a second offer
of the same number to the same buyer for ever after, so each account would spend its one chance
at that buyer on a conversation that never happened.

**NewOne Receiver is exactly this shape.** It sells through a Telegram mini app rather than a
chat, so it is seeded with no dialogue on purpose (**D20**); the whole of its recorded
conversation with the operator's account is ``/start`` and *"Choose an app below"*.

The live path was never exposed: `run_offers` refuses a buyer without automated settlement
before it writes a row, and the first test below pins that. What was exposed is the **dry run**,
which skips that gate and walked the empty script to its end — producing a rehearsal with an
empty transcript and no stated reason. Pre-flight now gives the reason, per account, and writes
an ``ABORTED`` row that B6 does not count, so the account is untouched either way.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, OfferState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer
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
        assert not (buyer.dialogue or []), "NewOne is read-and-assist (D20); it has no script"
        assert buyer.expects_otp is False


def test_preflight_refuses_a_buyer_with_no_dialogue(selling_world) -> None:
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = _newone(session)
        account = inventory.get_account(session, SELL_PHONE)

        check = selling.preflight(session, account, buyer, dry_run=False)

    assert check.ok is False
    assert check.verdict is Verdict.FAILED
    # The operator is told what to do instead, not just that it stopped.
    assert "no selling script" in check.detail
    assert "by hand" in check.detail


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
    """The hole was never in the live path, and this records why.

    `run_offers` refuses any buyer that does not support automated settlement before it writes
    a single row (**D20**). NewOne is that buyer. The guard added in pre-flight is depth behind
    this, not a substitute for it — and if this gate ever moves, the assertion below fails and
    says so.
    """
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = _newone(session)
        selling.seed_markers(session, buyer)
        # The operator's own installation has this on, so the live-runs gate is not what stops
        # a run here — the mini-app gate is.
        buyer.live_runs_enabled = True
        session.flush()

    with pytest.raises(ConflictError, match="mini-app buyer"):
        await selling.run_offers(buyer_key="newone", phones=[SELL_PHONE], dry_run=False)

    with session_scope() as session:
        assert not list(session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)))
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE


@pytest.mark.asyncio
async def test_a_dry_run_stops_at_preflight_instead_of_rehearsing_nothing(selling_world) -> None:
    """A dry run skips the mini-app gate, and used to walk the empty script to its end.

    Nothing was destroyed by that — the interpreter has no verb that signs an account out
    (**B25**) and a dry run is not an offer — but the operator got a rehearsal with an empty
    transcript and no reason for it. Pre-flight now says the reason, per account, and the row
    it writes is `ABORTED`, so **B6** still does not count it.
    """
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        selling.seed_markers(session, _newone(session))

    outcome = await selling.run_offers(buyer_key="newone", phones=[SELL_PHONE], dry_run=True)
    assert outcome.offers[0].verdict is Verdict.FAILED

    with session_scope() as session:
        rows = list(session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)))
        assert len(rows) == 1
        assert rows[0].state is OfferState.ABORTED, "a pre-flight stop is not an offer (B6)"

        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE, "the account was never offered"

        # And nothing is held against the account: give the buyer a script, and it passes.
        buyer = _newone(session)
        buyer.dialogue = [{"step": "open_chat"}]
        session.flush()
        assert selling.preflight(session, account, buyer, dry_run=False).ok is True
