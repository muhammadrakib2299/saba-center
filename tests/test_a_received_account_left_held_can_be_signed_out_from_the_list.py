# ruff: noqa: F811 — see the import of `env` below
"""An emergency stop of a *sign out at the end of the batch* run leaves a way to finish.

Found by the 2026-11-18 read of what the operator sees and does when selling from Inventory
(`bugs.md`, F1). The run hands every account over first and signs them out after the last one
(2026-10-19). An emergency stop halts that pass, and every account the buyer has already
received stays **held and signed in**, each saying *"sign it out by hand"*
(`test_sign_out_at_end_of_batch.py` pins that, and it is right: the stop says stop). What was
wrong is everything around it:

* the stop's dialog and toast said the rest *go back in stock*, and the console could not say
  otherwise, because the run's live view did not carry the mode it was started in;
* and **there was no by hand**. Inventory drew *Sign out* only for a sold row, from its sale,
  and a received account left held has no sale yet — the sale is written by the sign-out.

The rig is the end-to-end one; the doors are the routes' own functions, what the browser
reaches.
"""

from __future__ import annotations

import pytest
from people import a_person
from sqlalchemy import select
from test_run_offers_end_to_end import (
    SELLER,
    _offer,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.api.routes import accounts as accounts_routes
from app.server.api.routes import selling as selling_routes
from app.server.domain.states import Availability, OfferState
from app.server.infra.models import Account, Buyer, Offer, SellRun, Task
from app.server.services import selling
from app.server.services.settlement import SettlementRefused, settle

A, C = "526862462272", "526862462274"


async def _emergency_stop_after_the_first_was_received(env, monkeypatch) -> int:
    """TG-LioN received A; the operator pressed the emergency stop before C went out."""
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})

    def stop_requested(_run_id):
        return "emergency_stopped" if any(A in text for _peer, text in env["gw"].sent) else None

    monkeypatch.setattr(selling, "_stop_requested", stop_requested)
    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[A, C],
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
        sign_out_at_end=True,
    )
    assert outcome.stop_reason == "emergency_stopped"
    assert env["gw"].logged_out == [], "the stop halts the end-of-batch sign-out"
    with env["sf"]() as session:
        return session.scalar(select(SellRun.id))


@pytest.mark.asyncio
async def test_the_console_knows_the_run_signs_out_at_the_end(env, monkeypatch):
    """The stop dialog has to say what happens to received accounts, and for that it needs
    to know the run holds them until the end."""
    run_id = await _emergency_stop_after_the_first_was_received(env, monkeypatch)

    with env["sf"]() as session:
        live = selling_routes.live_run(run_id, session=session, _="test")
        (card,) = selling_routes.runs_board(session=session, _="test")

    assert getattr(live, "sign_out_at_end", None) is True
    assert getattr(card, "sign_out_at_end", None) is True


@pytest.mark.asyncio
async def test_a_received_account_left_held_offers_its_sign_out_on_the_list(env, monkeypatch):
    await _emergency_stop_after_the_first_was_received(env, monkeypatch)

    with env["sf"]() as session:
        offer = _offer(session, A)
        page = accounts_routes.list_accounts(availability=["held"], session=session, _="test")

    (row,) = page.items
    assert row.phone == A and row.availability == "held"
    # What the operator could not do: there was no sale on the row, so no *Sign out*.
    assert getattr(row, "owed_sign_out_offer_id", None) == offer.id
    assert getattr(row, "owed_sign_out_to", None) == "tglion"


@pytest.mark.asyncio
async def test_the_sign_out_on_the_list_goes_through_the_one_door(env, monkeypatch):
    """*Sign out* on the row is the existing resume, `POST /offers/{id}/settle`, behind its
    existing confirmation — the run's own token over this number, the archive, the sale
    written first. Safe mode stays on: the person's click opens the account's own window
    (**D131**)."""
    await _emergency_stop_after_the_first_was_received(env, monkeypatch)
    with env["sf"]() as session:
        offer_id = _offer(session, A).id

    with env["sf"]() as session:
        selling_routes.settle_offer(offer_id, session=session, principal=a_person())
        session.commit()
        task = session.scalar(select(Task).where(Task.kind == "settle_offer"))
        assert task is not None and task.payload["offer_id"] == offer_id

    try:
        await settle(offer_id)
    except SettlementRefused as exc:  # what the worker would have filed the task dead with
        pytest.fail(f"the sign-out was refused: {exc.code} — {exc.message}")

    assert env["gw"].logged_out == [A]
    with env["sf"]() as session:
        offer = _offer(session, A)
        assert offer.signed_out is True and offer.state is OfferState.SETTLED
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.SOLD


def test_a_number_the_buyer_did_not_receive_offers_no_sign_out(env):
    """Only a receipt opens this. A held number whose open offer the buyer never
    acknowledged — an answer nobody could read — is a question for a person (D98), and one
    the operator merely held back has no offer at all: neither is offered a sign-out."""
    _seed(env, scripts={A: [], C: []})
    with env["sf"]() as session:
        buyer_id = session.scalar(select(Offer.buyer_id).limit(1)) or session.scalar(
            select(Buyer.id)
        )
        session.add(
            Offer(
                account_phone=A,
                buyer_id=buyer_id,
                state=OfferState.NEEDS_ATTENTION,
                dry_run=False,
                signed_out=False,
            )
        )
        for account in session.scalars(select(Account)):
            account.availability = Availability.HELD
        session.commit()

    with env["sf"]() as session:
        page = accounts_routes.list_accounts(availability=["held"], session=session, _="test")

    assert sorted(row.phone for row in page.items) == sorted([A, C])
    assert [getattr(row, "owed_sign_out_offer_id", "no such field") for row in page.items] == [
        None,
        None,
    ]
