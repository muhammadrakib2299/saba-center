# ruff: noqa: F811 — see the import of `env` below
"""One account's failure is that account's, and the run goes on (WORKFLOWS §4.3, 2026-11-18).

The section says it: *an exception inside one account is that account's failure, on its offer
row … nothing escapes*. It was true of the conversation, whose own exceptions are filed on the
offer. It was not true of two steps around it:

* the **read-back** after each account (`refusals.read_back`): the history read is guarded, and
  the record pass behind it — written *"a run must never fail because a read-back did"* — was
  not;
* the offer's **database steps** (`_offer_one`): the pre-flight and the row, and the filing of
  the verdict.

An error in either left the loop. The run failed, every number after it went unoffered, and
with *sign out at the end of the batch* every account the buyer had already received stayed
held and signed in, with *sign it out by hand* on each.

Two in a row still stop a run (**D82**); a sale that cannot be written still stops it
(`test_run_offers_end_to_end`). Both are a decision; one account's database error was not.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The end-to-end rig, reused, as `test_sign_out_at_end_of_batch` reuses it: imported as the
# top-level module pytest loads it as, and `env` lands under its own name (F811).
from test_run_offers_end_to_end import (
    SELLER,
    _offer,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.domain.states import Availability, OfferState, RunState, Verdict
from app.server.infra.models import Account, SellRun
from app.server.services import selling

A, C = "526862462272", "526862462274"


async def _run(env, token: str, *, sign_out_at_end: bool):
    return await selling.run_offers(
        buyer_key="tglion",
        phones=[A, C],
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
        sign_out_at_end=sign_out_at_end,
    )


def _account(session, phone: str) -> Account:
    return session.scalar(select(Account).where(Account.phone == phone))


@pytest.mark.asyncio
async def test_a_record_pass_that_fails_does_not_fail_the_run(env, monkeypatch):
    """The fault as it was found: two numbers, the sign-out at the end of the batch, and the
    record pass behind the first read-back raising."""
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})

    def the_record_pass_fails(*_args, **_kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(
        "app.server.services.reconciliation.reconcile_from_record", the_record_pass_fails
    )

    outcome = await _run(env, token, sign_out_at_end=True)

    assert [o.phone for o in outcome.offers] == [A, C], "the second number was never offered"
    assert sorted(env["gw"].logged_out) == sorted([A, C]), "received, and left signed in"
    assert outcome.stop_reason == "completed"
    with env["sf"]() as session:
        for phone in (A, C):
            assert _offer(session, phone).signed_out is True
            assert _account(session, phone).availability is Availability.SOLD
        assert session.scalar(select(SellRun)).state is RunState.COMPLETED


@pytest.mark.asyncio
async def test_an_offer_whose_row_could_not_be_written_is_that_numbers_failure(env, monkeypatch):
    """The error comes in the transaction that makes the offer's row, which takes the row and
    the account's change with it: nothing was sent, and the number is where it was."""
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})
    hold = selling.hold_for_the_offer

    def the_database_refuses_the_first(session, account, owner):
        if account.phone == A:
            raise RuntimeError("database is locked")
        return hold(session, account, owner)

    monkeypatch.setattr(selling, "hold_for_the_offer", the_database_refuses_the_first)

    outcome = await _run(env, token, sign_out_at_end=False)

    assert [o.phone for o in outcome.offers] == [A, C], "the run ended on the first number"
    assert outcome.offers[0].verdict is Verdict.FAILED
    assert outcome.offers[0].error is True
    assert "database is locked" in outcome.offers[0].detail
    assert env["gw"].logged_out == [C]
    assert not any(A in text for _peer, text in env["gw"].sent), "nothing went out for it"
    with env["sf"]() as session:
        assert _offer(session, A) is None
        assert _account(session, A).availability is Availability.SELLABLE
        assert _account(session, C).availability is Availability.SOLD


@pytest.mark.asyncio
async def test_a_verdict_that_could_not_be_filed_holds_the_number_and_the_run_goes_on(
    env, monkeypatch
):
    """The number went over and the buyer answered; then the write that files the answer
    failed. The buyer may be holding the account, so it is held for a person — the rule a
    conversation that threw has always had — and it is not signed out on a verdict that was
    never written down. The next number is offered and signed out as usual."""
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})
    hold = selling._hold_an_unconfirmed_handover

    def the_filing_fails_for_the_first(offer, account, **kwargs):
        if offer.account_phone == A:
            raise RuntimeError("disk I/O error")
        return hold(offer, account, **kwargs)

    monkeypatch.setattr(selling, "_hold_an_unconfirmed_handover", the_filing_fails_for_the_first)

    outcome = await _run(env, token, sign_out_at_end=True)

    assert [o.phone for o in outcome.offers] == [A, C], "the run ended on the first number"
    assert env["gw"].logged_out == [C]
    with env["sf"]() as session:
        offer = _offer(session, A)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.offer_error"
        assert offer.signed_out is False
        account = _account(session, A)
        assert account.availability is Availability.HELD
        assert "after the number was sent" in (account.held_reason or "")
        assert _account(session, C).availability is Availability.SOLD


@pytest.mark.asyncio
async def test_two_in_a_row_still_stop_the_run(env, monkeypatch):
    """**D82**'s rope is unchanged: two errors that are not the number's, one after another,
    are the machine's, and the run stops on them — by its own rule, with what the buyer
    already has still signed out at the end."""
    phones = [A, C, "526862462275"]
    token = _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in phones})
    hold = selling.hold_for_the_offer

    def the_database_refuses_two(session, account, owner):
        if account.phone in (C, phones[2]):
            raise RuntimeError("database is locked")
        return hold(session, account, owner)

    monkeypatch.setattr(selling, "hold_for_the_offer", the_database_refuses_two)

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
        sign_out_at_end=True,
    )

    assert outcome.stop_reason == "error"
    assert [o.phone for o in outcome.offers] == phones
    assert env["gw"].logged_out == [A], "the account the buyer received was signed out"
