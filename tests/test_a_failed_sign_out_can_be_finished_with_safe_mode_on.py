# ruff: noqa: F811 — see the import of `env` below
"""A sign-out that failed once can be finished from the app, with safe mode on.

Found by the 2026-11-18 read of the run, server side (`bugs.md`, G). Safe mode is on by
default, and the one-way door refuses on it first (`settlement.settle`). Three places open the
account's own window for the door — a hand-sale recorded with its sign-out, and a run, around
each account and around its end-of-batch sign-out — and the resume was none of them. So
`POST /offers/{id}/settle`, behind Inventory's *Sign out* (one row, or *SIGN OUT* typed for
many), answered *Sign-out queued*, and the task was refused three times on `telegram.safe_mode`
and died. The same root under two more doors: a hand-sale whose sign-out failed relocks the
window, so its retries meet safe mode; and after a restart no window is open at all.

`docs/DECISIONS.md` (D71), WORKFLOWS §13 and the gateway's own refusal all say the resume works.
Safe mode is **on** here, as it is in production, and nothing pins it off.
"""

from __future__ import annotations

import asyncio

from people import a_person, a_program
from sqlalchemy import select
from test_run_offers_end_to_end import (
    SELLER,
    _offer,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server import worker
from app.server.api.routes import selling as selling_routes
from app.server.domain.states import Availability, OfferState, TaskState
from app.server.infra.models import Account, Offer, Sale, Task
from app.server.infra.telegram.fake import FakeAccountSession
from app.server.services import safety, selling

A = "526862462272"


def _a_sign_out_that_failed(env, monkeypatch) -> int:
    """A live run: TG-LioN's receipt, the sale written, and the sign-out dropped by the exit.

    The first sign-out fails; every one after it goes through, if the door lets it."""
    token = _seed(env, scripts={A: [tglion_receipt(A)]})
    real = FakeAccountSession.log_out
    calls = {"made": 0}

    async def log_out(self):
        calls["made"] += 1
        if calls["made"] == 1:
            raise RuntimeError("the exit dropped during the sign-out")
        return await real(self)

    monkeypatch.setattr(FakeAccountSession, "log_out", log_out)
    asyncio.run(
        selling.run_offers(
            buyer_key="tglion",
            phones=[A],
            dry_run=False,
            seller_phone=SELLER,
            actor="test",
            confirm_token=token,
        )
    )
    with env["sf"]() as session:
        offer = _offer(session, A)
        assert offer.handover_ack_at is not None
        assert offer.error_code == "settlement.logout_failed"
        assert offer.signed_out is False and offer.state is OfferState.NEEDS_ATTENTION
        assert session.scalar(select(Sale).where(Sale.offer_id == offer.id)) is not None
        offer_id = offer.id
    assert safety.active(A), "the run shut the window behind it, as it should"
    return offer_id


def _press_sign_out(env, offer_id: int, principal=None) -> None:
    """Inventory's *Sign out*, after its confirmation: the route's own function, then commit."""
    with env["sf"]() as session:
        selling_routes.settle_offer(offer_id, session=session, principal=principal or a_person())
        session.commit()


def _settle_task(env) -> Task:
    with env["sf"]() as session:
        task = session.scalar(select(Task).where(Task.kind == "settle_offer"))
        assert task is not None
        return task


def test_the_sign_out_on_the_list_finishes_a_failed_one(env, monkeypatch):
    offer_id = _a_sign_out_that_failed(env, monkeypatch)

    _press_sign_out(env, offer_id)
    assert worker.run_once("worker-test") is True

    task = _settle_task(env)
    with env["sf"]() as session:
        offer = session.get(Offer, offer_id)
        # What the operator met: *Sign-out queued*, then a task that died on safe mode.
        assert offer.signed_out is True, f"the resume was refused: {task.last_error}"
        assert offer.state is OfferState.SETTLED
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.SOLD
    assert task.state is TaskState.DONE
    assert env["gw"].logged_out == [A]
    assert safety.active(A), "the door shuts the window again the moment it is done"


def test_a_resume_queued_before_a_restart_still_finishes(env, monkeypatch):
    """The window lives in memory. A resume that was queued and then outlived the process —
    a restart, a power cut — met safe mode when the worker reached it."""
    offer_id = _a_sign_out_that_failed(env, monkeypatch)
    _press_sign_out(env, offer_id)
    safety.reset()  # the restart: every window gone, the queued task still there

    assert worker.run_once("worker-test") is True

    with env["sf"]() as session:
        offer = session.get(Offer, offer_id)
        assert offer.signed_out is True, f"the resume was refused: {_settle_task(env).last_error}"


def test_a_hand_sales_sign_out_that_failed_is_tried_again(env, monkeypatch):
    """A hand-sale recorded with its sign-out opens the window and queues the same task. A
    failed sign-out relocks the window, and the worker's retry then met safe mode."""
    offer_id = _a_sign_out_that_failed(env, monkeypatch)
    with env["sf"]() as session:
        # The task as `manual_sales.record` queues it, with the person's window it opened.
        worker.enqueue(
            session,
            "settle_offer",
            {"offer_id": offer_id, "by_a_person": True},
            idempotency_key=f"settle:{offer_id}",
        )
        session.commit()

    assert worker.run_once("worker-test") is True

    with env["sf"]() as session:
        offer = session.get(Offer, offer_id)
        assert offer.signed_out is True, f"the retry was refused: {_settle_task(env).last_error}"


def test_a_programs_key_opens_no_window(env, monkeypatch):
    """Signing a number out is a person's act (review §7 item 6, as the hand-sale's own
    sign-out already is). A key holding ``sell.run`` still queues the resume, as it always
    could; with safe mode on, nothing opens the door for it."""
    offer_id = _a_sign_out_that_failed(env, monkeypatch)

    _press_sign_out(env, offer_id, principal=a_program())
    assert safety.active(A)
    assert worker.run_once("worker-test") is True

    with env["sf"]() as session:
        assert session.get(Offer, offer_id).signed_out is False
    assert "telegram.safe_mode" in (_settle_task(env).last_error or "") or "Safe mode" in (
        _settle_task(env).last_error or ""
    )
    assert env["gw"].logged_out == []


def test_a_resume_the_door_would_refuse_opens_nothing(env, monkeypatch):
    """The window is opened only for an offer the door would take: here the buyer refused the
    number after its receipt, which no sign-out may follow."""
    offer_id = _a_sign_out_that_failed(env, monkeypatch)
    with env["sf"]() as session:
        offer = session.get(Offer, offer_id)
        from app.server.domain.states import Verdict

        offer.verdict = Verdict.REJECTED
        session.commit()

    _press_sign_out(env, offer_id)

    assert safety.active(A)
