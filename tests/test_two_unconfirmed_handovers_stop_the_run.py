"""Two numbers in a row handed over with no receipt stop the run (**D135**).

The owner's decision of 2026-11-18. A number whose login code went to the buyer, and whose
answer settled nothing, is held for a person (**D98**, `handover.unconfirmed`): nothing is
lost yet, but the buyer may be signed in to it. One such number is that number's story. Two in
a row is a buyer that has stopped answering the way its markers read — a reworded receipt, a
bot gone quiet after the code — and every further number would be handed over into the same
silence. **D98** named the guard it would want if held numbers piled up; this is it, built on
the two-refused-sign-outs rule beside it.

Driven through the real `run_offers` rig, with the login-code round trip in the script.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _run, _seed, tglion_receipt
from test_run_offers_end_to_end import env as _run_rig

from app.server.domain.states import RunState
from app.server.infra.models import Buyer, SellRun
from app.server.infra.telegram.fake import FakeAccount

#: The end-to-end rig, under the name the tests take it by (see the refused-sign-outs file).
env = _run_rig

PHONES = ["526862462271", "526862462272", "526862462273", "526862462274"]

#: One login code per number, none of them a piece of any number, so the in-memory buyer can
#: answer each code on its own.
CODES = {phone: str(digit) * 5 for phone, digit in zip(PHONES, (1, 3, 4, 9), strict=True)}

DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 5},
    {"step": "read_otp", "delay_s": 0},
    {"step": "await", "kind": "received", "timeout_s": 5},
    {"step": "sign_out_required"},
    {"step": "await_final", "timeout_s": 2},
    {"step": "classify"},
]

SILENCE: list[str] = []


def _buyer_answers(env, token_phones: dict[str, list[str] | None]) -> str:
    """Seed the rig, then give each number the code round trip and the given answer to its
    code. ``None`` is a number whose login code never arrives — nothing is handed over."""
    token = _seed(env, scripts={phone: [] for phone in token_phones})
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        buyer.dialogue = DIALOGUE
        buyer.code_attempts = 1
        buyer.code_wait_seconds = 1
        session.commit()
    chat = env["gw"].chat(7407502440)
    replies: dict[str, list[str]] = {}
    for phone, answer in token_phones.items():
        replies[phone] = [f"[\U0001f1f2\U0001f1fd]-Send Code +{phone}"]
        env["gw"].accounts[phone] = FakeAccount(
            login_code=CODES[phone] if answer is not None else None
        )
        if answer is not None:
            replies[CODES[phone]] = list(answer)
    chat.replies = replies
    return token


def _sent_numbers(env) -> list[str]:
    return [text.lstrip("+") for _peer, text in env["gw"].sent if text.lstrip("+") in PHONES]


@pytest.mark.asyncio
async def test_two_unconfirmed_handovers_in_a_row_stop_the_run(env):
    token = _buyer_answers(env, dict.fromkeys(PHONES[:3], SILENCE))

    outcome = await _run(env, token, PHONES[:3])

    assert outcome.stop_reason == "handovers_unconfirmed", [o.detail for o in outcome.offers]
    assert len(outcome.offers) == 2
    assert _sent_numbers(env) == PHONES[:2], "the third number was never handed over"
    with env["sf"]() as session:
        run = session.scalar(select(SellRun))
        assert run.state is RunState.STOPPED
        assert run.stop_reason == "handovers_unconfirmed"


@pytest.mark.asyncio
async def test_a_confirmed_handover_in_between_starts_the_count_again(env):
    token = _buyer_answers(
        env,
        {
            PHONES[0]: SILENCE,
            PHONES[1]: [tglion_receipt(PHONES[1])],
            PHONES[2]: SILENCE,
        },
    )

    outcome = await _run(env, token, PHONES[:3])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert len(outcome.offers) == 3


@pytest.mark.asyncio
async def test_a_number_that_was_never_handed_over_does_not_start_the_count_again(env):
    """Between the two, a number whose login code never arrived: nothing went to the buyer,
    so it says nothing about whether the buyer is answering hand-overs."""
    token = _buyer_answers(
        env, {PHONES[0]: SILENCE, PHONES[1]: None, PHONES[2]: SILENCE, PHONES[3]: SILENCE}
    )

    outcome = await _run(env, token, PHONES)

    assert outcome.stop_reason == "handovers_unconfirmed", [o.detail for o in outcome.offers]
    assert len(outcome.offers) == 3
    assert PHONES[3] not in _sent_numbers(env)
