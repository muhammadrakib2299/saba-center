# ruff: noqa: F811 — see the import of `env` below
"""*Sign out at the end of the batch*: every account handed over first, then one sign-out pass
over only the accounts the buyer received.

The operator's choice, per run, in the selling modal (2026-10-19). Off, nothing changes: each
account is signed out on its own receipt, which ``test_run_offers_end_to_end`` covers. On:

* no account is signed out while the batch is still being offered;
* when it is, only the accounts the buyer received go through the door — a duplicate stays
  signed in, and so does anything else the buyer did not keep;
* an emergency stop halts the pass and leaves each received account *held*, saying it still
  needs signing out by hand; an ordinary stop does not — the buyer already has them.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The end-to-end rig, reused. Imported as the **top-level** module pytest loads it as (the tests
# dir is on sys.path during collection), NOT via `tests.…`: `tgcrypto` — pulled in by opentele —
# ships its own top-level `tests` package into site-packages, which shadows this one. `env` is a
# fixture, so it must land under that name here, which every test's `env` parameter "redefines"
# (F811).
from test_run_offers_end_to_end import (
    SELLER,
    _offer,
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.domain.states import Availability, OfferState, RunState
from app.server.infra.models import Account, SellRun
from app.server.services import selling, settlement

A, B, C = "526862462272", "526862462273", "526862462274"
DUPLICATE = "\U0001f44e Number already exists"


async def _run(env, token: str, phones: list[str]):
    return await selling.run_offers(
        buyer_key="tglion",
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
        sign_out_at_end=True,
    )


@pytest.fixture
def events(monkeypatch):
    """What the run did, in order: each offer made and each sign-out started."""
    seen: list[tuple[str, object]] = []
    offer_one, settle = selling._offer_one, settlement.settle

    async def recording_offer(*args, **kwargs):
        result = await offer_one(*args, **kwargs)
        seen.append(("offer", result.phone))
        return result

    async def recording_settle(offer_id, **kwargs):
        seen.append(("settle", offer_id))
        return await settle(offer_id, **kwargs)

    monkeypatch.setattr(selling, "_offer_one", recording_offer)
    monkeypatch.setattr(settlement, "settle", recording_settle)
    return seen


@pytest.mark.asyncio
async def test_the_batch_is_handed_over_first_and_only_what_the_buyer_received_signs_out(
    env, events
):
    token = _seed(
        env,
        scripts={A: [tglion_receipt(A)], B: [DUPLICATE], C: [tglion_receipt(C)]},
    )

    outcome = await _run(env, token, [A, B, C])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    kinds = [kind for kind, _ in events]
    assert kinds == ["offer", "offer", "offer", "settle", "settle"], events
    assert sorted(env["gw"].logged_out) == sorted([A, C])

    with env["sf"]() as session:
        for phone in (A, C):
            offer = _offer(session, phone)
            assert offer.signed_out is True
            assert offer.state is OfferState.SETTLED
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account.availability is Availability.SOLD
            assert account.held_reason is None
        duplicate = _offer(session, B)
        assert duplicate.signed_out is False
        assert B not in env["gw"].logged_out
        run = session.scalar(select(SellRun))
        assert run.params["sign_out_at_end"] is True
        assert run.state is RunState.COMPLETED


@pytest.mark.asyncio
async def test_while_the_batch_runs_a_received_account_is_held_not_sellable(env, monkeypatch):
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})
    seen: list[Availability] = []
    offer_one = selling._offer_one

    async def look_at_the_first(*args, **kwargs):
        result = await offer_one(*args, **kwargs)
        if result.phone == C:
            with env["sf"]() as session:
                seen.append(session.scalar(select(Account).where(Account.phone == A)).availability)
        return result

    monkeypatch.setattr(selling, "_offer_one", look_at_the_first)
    await _run(env, token, [A, C])

    # While C was being offered, A — already received — was held, and not yet signed out.
    assert seen == [Availability.HELD]
    assert sorted(env["gw"].logged_out) == sorted([A, C])


def _stopped_once_the_first_number_has_gone(env, monkeypatch, reason: str) -> None:
    """The operator presses the button while the first number is with the buyer.

    The moment matters since review S4: a stop that is already standing when a number is
    about to go out keeps that number back (`test_a_stopped_run_sends_nothing_more.py`).
    These two tests are about the other case — the buyer has A — and used to say so with a
    stop that was simply always on, which only worked while nothing asked before sending.
    """

    def stop_requested(_run_id):
        return reason if any(A in text for _peer, text in env["gw"].sent) else None

    monkeypatch.setattr(selling, "_stop_requested", stop_requested)


@pytest.mark.asyncio
async def test_an_emergency_stop_leaves_the_received_held_and_says_so(env, monkeypatch):
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})
    _stopped_once_the_first_number_has_gone(env, monkeypatch, "emergency_stopped")

    outcome = await _run(env, token, [A, C])

    assert outcome.stop_reason == "emergency_stopped"
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        offer = _offer(session, A)
        assert offer.signed_out is False
        assert offer.error_code == "settlement.batch_sign_out_missed"
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.HELD
        assert "sign it out by hand" in account.held_reason
        assert _offer(session, C) is None, "the stop came before the second account"


@pytest.mark.asyncio
async def test_an_ordinary_stop_still_signs_out_what_the_buyer_has(env, monkeypatch):
    token = _seed(env, scripts={A: [tglion_receipt(A)], C: [tglion_receipt(C)]})
    _stopped_once_the_first_number_has_gone(env, monkeypatch, "stop_requested")

    outcome = await _run(env, token, [A, C])

    assert outcome.stop_reason == "stop_requested"
    assert env["gw"].logged_out == [A]
    with env["sf"]() as session:
        assert _offer(session, A).signed_out is True
