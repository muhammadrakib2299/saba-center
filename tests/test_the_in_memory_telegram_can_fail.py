# ruff: noqa: F811 — see the import of `env` below
"""The in-memory Telegram can fail the ways the real one does, and remembers how it was dialled.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T7**). Every finding in the
review's Telegram section is about a dial: from which exit, into what answer, how many at
once. The test double answered none of it. `FakeGateway.account_session` never raised, ignored
the exit it was handed and counted no connection — so no test could say *nothing dialled it*,
*the exit it went through is the one on its row* or *one open connection per number*, and the
fixes for T1 to T4 each built a seam of their own to say it.

Three things, and the real adapter is the model for each:

* **Every connection asked for is recorded**, with the exit it would have gone through, and
  how many are open on a number right now. A second one on a number that already has one is
  refused the way the real one is — one ``.session`` file carries one client (**B23**, **I6**)
  — so that rule is held for every test in the suite that dials, not only for the ones that
  thought to ask.
* **The connect can be scripted to fail**: with a wait (review T3), with Telegram ending the
  session, with an exit that does not answer.
* **A call can be scripted to go unanswered**, and then does what the adapter does at its
  deadline (review T4) — without the wait.
"""

from __future__ import annotations

import pytest

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    A_RECEIPT,
    PHONE,
    _rows,
    _rows_without_an_offer,
    _run,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.states import Availability, OfferState
from app.server.infra.models import Proxy
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.gateway import SessionEnded, TelegramError
from app.server.services import possession, verification


def _credential(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        return verification.build_credential(session, account)


# ------------------------------------------------------------------ what was dialled


async def test_every_connection_is_recorded_with_the_exit_it_went_through(env):
    _seed(env, after_the_code=[])

    await verification.verify_account(PHONE, owner="worker-test")

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        exit_ = session.get(Proxy, account.proxy_id)
    assert env["gw"].opens == [PHONE]
    phone, through = env["gw"].opened_through[0]
    assert phone == PHONE
    # *The exit it went through is the one on its row* — the sentence T1 and T2 are about.
    assert (through.host, through.port) == (exit_.host, exit_.port)


async def test_the_connections_open_on_a_number_are_counted(env):
    _seed(env, after_the_code=[])
    gw = env["gw"]

    client = await gw.account_session(_credential(env))
    assert gw.open_now(PHONE) == 1
    await client.close()

    assert gw.open_now(PHONE) == 0
    assert gw.most_open_at_once(PHONE) == 1


async def test_a_second_connection_on_one_number_is_refused(env):
    """One ``.session`` file carries one client. The real one answers *database is locked* —
    and can leave the file corrupt, which loses the account."""
    _seed(env, after_the_code=[])
    gw = env["gw"]
    first = await gw.account_session(_credential(env))

    with pytest.raises(TelegramError) as refused:
        await gw.account_session(_credential(env))

    assert "database is locked" in refused.value.message
    assert gw.open_now(PHONE) == 1, "the refused one was counted as open"
    await first.close()
    again = await gw.account_session(_credential(env))  # and now there is room
    await again.close()


async def test_closing_twice_is_closing_once(env):
    """Every caller closes in a ``finally``, and some paths reach two of them."""
    _seed(env, after_the_code=[])
    gw = env["gw"]
    client = await gw.account_session(_credential(env))

    await client.close()
    await client.close()

    assert gw.open_now(PHONE) == 0


async def test_a_sale_from_offer_to_sign_out_never_has_two_connections_on_the_number(env):
    """The run opens the account to read its login code, and the door opens it again to sign
    it out. One after the other — which nothing in the suite could say before."""
    token = _seed(env, after_the_code=[A_RECEIPT])

    await _run(token)

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.SETTLED and account.availability is Availability.SOLD
    gw = env["gw"]
    assert gw.opens.count(PHONE) >= 2, "the run and the sign-out each open it"
    assert gw.most_open_at_once(PHONE) == 1
    assert gw.open_now(PHONE) == 0, "a connection was left open behind the sale"


# ------------------------------------------------------------------ a connect that fails


async def test_a_connect_can_be_told_to_fail_as_telegram_ending_the_session(env):
    """``AUTH_KEY_DUPLICATED``, as the real adapter raises it (review T6 is about its readers)."""
    _seed(env, after_the_code=[])
    gw = env["gw"]
    gw.accounts[PHONE].connect_error = SessionEnded(
        f"{PHONE}: Telegram revoked the key: it was in use from two places (AUTH_KEY_DUPLICATED)"
    )

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "dead"
    assert gw.opens == [PHONE] and gw.open_now(PHONE) == 0


async def test_a_connect_can_be_told_to_fail_as_an_exit_that_does_not_answer(env):
    _seed(env, after_the_code=[])
    gw = env["gw"]
    gw.accounts[PHONE].connect_error = TelegramError(f"Could not connect as {PHONE}: timed out")

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "unreachable"
    # A miss the exit may be to blame for is tried once more, and only that kind.
    assert gw.opens == [PHONE, PHONE]


# ------------------------------------------------------------------ a call nobody answers


async def test_a_call_can_be_told_to_go_unanswered(env):
    """What the real adapter does at its deadline (review T4), without the wait."""
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].unanswered = {"sessions"}

    with pytest.raises(TelegramError) as stopped:
        await possession.end_other_sessions_task(
            PHONE, owner="worker-test", reason="the hourly sweep found another device"
        )

    assert isinstance(stopped.value, TimeoutError)
    assert "did not answer" in stopped.value.message
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.lease_owner is None, "the account was left held behind the silence"
    assert env["gw"].open_now(PHONE) == 0


async def test_who_am_i_unanswered_is_unreachable_as_it_is_on_the_real_one(env):
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].unanswered = {"whoami"}

    client = await env["gw"].account_session(_credential(env))
    try:
        result = await client.whoami()
    finally:
        await client.close()

    assert result.outcome is VerifyOutcome.UNREACHABLE
    assert "did not answer" in result.detail
