# ruff: noqa: F811 — see the import of `env` below
"""A run that has been stopped does not send the number it was about to send.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **S4**). A run's offers are made
one at a time, so the one offer an Emergency Stop finds still at pre-flight is the number the
run is working on at that moment: its own connection is being opened, the other devices signed
out. The stop aborted that row and put the account back to *sellable* — and the run, which
asks about a stop only between accounts and while it holds a login code, went on and **sent the
number to the buyer**. The code was then held back, so nothing was handed over; but the buyer
had been shown a number the operator had stopped, and a buyer that has seen a number can
answer *already exists* the next time it is offered for real.

The stop is asked once more now, at the last moment it is still free: just before the number
goes out.

No network: Telegram is the in-memory one, and the operator presses the button while the
account's own connection is being opened.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    _rows,
    _run,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.states import Availability, OfferState, RunState, Verdict
from app.server.infra.models import Buyer, SellRun
from app.server.services import selling, verification


def _stopped_while_the_account_is_dialled(env, monkeypatch, *, emergency: bool) -> None:
    """The operator presses *Stop* — or *Emergency stop* — while this number's own connection
    is being opened: after its offer row exists, before anything has gone to the buyer."""
    real = verification.open_account

    async def open_account(credential, **kwargs):
        with env["sf"]() as session:
            run = session.scalar(select(SellRun))
            selling.request_stop(session, run.id, actor="operator", emergency=emergency)
            session.commit()
        return await real(credential, **kwargs)

    monkeypatch.setattr(verification, "open_account", open_account)


def _sent_to_the_buyer(env) -> list[str]:
    return [text for peer_id, text in env["gw"].sent if peer_id == BUYER["peer_id"]]


def _the_number_went(env) -> bool:
    return any(PHONE in text for text in _sent_to_the_buyer(env))


async def test_a_run_nobody_stops_sends_the_number(env):
    """The other half of every test below: this rig does hand numbers over."""
    token = _seed(env, after_the_code=[])

    await _run(token)

    assert _the_number_went(env)


@pytest.mark.parametrize("emergency", [True, False], ids=["emergency_stop", "stop"])
async def test_a_stop_before_the_number_goes_sends_nothing(env, monkeypatch, emergency):
    token = _seed(env, after_the_code=[])
    _stopped_while_the_account_is_dialled(env, monkeypatch, emergency=emergency)

    await _run(token)

    assert not _the_number_went(env), (
        f"the buyer was sent the number after the run was stopped: {_sent_to_the_buyer(env)}"
    )
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.ABORTED
        assert offer.verdict is Verdict.STOPPED
        # Ours, in stock, and nobody is holding it.
        assert account.availability is Availability.SELLABLE
        assert account.lease_owner is None
        assert session.scalar(select(SellRun)).state is RunState.STOPPED
    # Its own connection was put down, not left open behind the stop.
    assert ("close", PHONE) in env["gw"].calls


async def test_an_emergency_stops_own_record_is_not_written_over(env, monkeypatch):
    """The stop wrote *why* on the row. The run then filed its own ending over it."""
    token = _seed(env, after_the_code=[])
    _stopped_while_the_account_is_dialled(env, monkeypatch, emergency=True)

    await _run(token)

    with env["sf"]() as session:
        offer, _ = _rows(session)
        assert offer.error_code == "run.emergency_stopped"
        assert "emergency stop" in (offer.error_detail or "")
        assert session.scalar(select(SellRun)).stop_reason == "emergency_stopped"


async def test_a_number_the_stop_kept_back_can_still_be_offered(env, monkeypatch):
    """The buyer never saw it, so it has not been offered (**B6**)."""
    token = _seed(env, after_the_code=[])
    _stopped_while_the_account_is_dialled(env, monkeypatch, emergency=True)
    await _run(token)

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        taken, skipped = selling.eligible(session, buyer, [PHONE])

    assert [account.phone for account in taken] == [PHONE], skipped


async def test_the_row_says_the_run_was_stopped_and_nothing_was_sent(env, monkeypatch):
    token = _seed(env, after_the_code=[])
    _stopped_while_the_account_is_dialled(env, monkeypatch, emergency=False)

    await _run(token)

    with env["sf"]() as session:
        offer, _ = _rows(session)
        said = offer.error_detail or ""
    assert "stopped" in said and "nothing" in said.lower(), said
