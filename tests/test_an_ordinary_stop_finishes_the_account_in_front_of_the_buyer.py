# ruff: noqa: F811 — see the import of `env` below
"""An ordinary stop finishes the account already in front of the buyer (**D130**).

The owner's decision of 2026-11-18. *Stop after this account* used to cancel inside the offer
too: the run asks about a stop before the number goes out and again while it holds the login
code (review S4), and both stops answered yes. So an account whose number had gone but whose
code had not was not handed over — and the buyer, which had been shown the number, would answer
*already exists* if it were offered again (B6): burnt with that buyer, sold to nobody.

Now:

* **before the number goes**, either stop keeps it back, as before;
* **once the number has gone**, an ordinary stop lets the account finish — the code, the
  receipt, the sign-out, as a run nobody stopped — and the run stops after it;
* **the emergency stop** still cancels inside the offer: a code not yet sent is kept back.

The rig is the bulk-click one: TG-LioN asks for the code, the account's own Telegram has it,
and the buyer sends its receipt once it has gone. Safe mode is on.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_a_bulk_click_does_not_take_a_number_from_a_buyer import (
    A_RECEIPT,
    BUYER,
    CODE,
    PHONE,
    _account,
    _run,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.states import Availability
from app.server.infra.models import Offer, SellRun
from app.server.infra.telegram.fake import FakeSellerSession
from app.server.services import selling, verification


def _press(env, *, emergency: bool) -> None:
    with env["sf"]() as session:
        run = session.scalar(select(SellRun))
        selling.request_stop(session, run.id, actor="operator", emergency=emergency)
        session.commit()


def _stopped_before_the_number(env, monkeypatch, *, emergency: bool) -> None:
    """Pressed while the account's own connection is being opened: nothing has gone yet."""
    real = verification.open_account

    async def open_account(credential, **kwargs):
        _press(env, emergency=emergency)
        return await real(credential, **kwargs)

    monkeypatch.setattr(verification, "open_account", open_account)


def _stopped_after_the_number(env, monkeypatch, *, emergency: bool) -> None:
    """Pressed while the buyer is asking for the code: the number has gone, the code has not."""
    real = FakeSellerSession.await_reply
    pressed: list[bool] = []

    async def await_reply(self, peer, after_id, timeout_s):
        if not pressed and _sent(env, PHONE):
            pressed.append(True)
            _press(env, emergency=emergency)
        return await real(self, peer, after_id, timeout_s)

    monkeypatch.setattr(FakeSellerSession, "await_reply", await_reply)


def _sent(env, text: str) -> bool:
    return any(text in sent for peer_id, sent in env["gw"].sent if peer_id == BUYER["peer_id"])


def _stop_reason(env) -> str | None:
    with env["sf"]() as session:
        return session.scalar(select(SellRun.stop_reason))


@pytest.mark.parametrize("emergency", [False, True], ids=["stop", "emergency_stop"])
async def test_before_the_number_goes_either_stop_keeps_it_back(env, monkeypatch, emergency):
    token = _seed(env, after_the_code=[A_RECEIPT])
    _stopped_before_the_number(env, monkeypatch, emergency=emergency)

    await _run(token)

    assert not _sent(env, PHONE)
    assert _account(env).availability is Availability.SELLABLE


async def test_an_ordinary_stop_after_the_number_finishes_the_account(env, monkeypatch):
    token = _seed(env, after_the_code=[A_RECEIPT])
    _stopped_after_the_number(env, monkeypatch, emergency=False)

    await _run(token)

    # What the old rule cost: the code held back from a buyer that had the number, and the
    # number burnt with that buyer.
    assert _sent(env, CODE), "the login code was held back after the number had gone"
    assert env["gw"].logged_out == [PHONE]
    assert _account(env).availability is Availability.SOLD
    with env["sf"]() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.signed_out is True
    assert _stop_reason(env) == "stop_requested"


async def test_the_emergency_stop_still_keeps_the_code_back(env, monkeypatch):
    token = _seed(env, after_the_code=[A_RECEIPT])
    _stopped_after_the_number(env, monkeypatch, emergency=True)

    await _run(token)

    assert _sent(env, PHONE)
    assert not _sent(env, CODE), "the emergency stop let the code go"
    assert env["gw"].logged_out == []
    assert _account(env).availability is not Availability.SOLD
    assert _stop_reason(env) == "emergency_stopped"
