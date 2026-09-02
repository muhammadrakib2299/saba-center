"""A login code is held for a beat, then submitted — and a stop inside that beat stops it.

The code is not forwarded at the instant it lands. It is captured, held for
``otp_submit_delay_seconds`` (one second by default, configurable, and overridable per dialogue
step), and only then sent.

That pause is not decoration. It is the last moment at which being wrong is still free: a code
that has not been submitted is an account that has not been handed over. Everywhere else in an
offer a stop is honoured only *between* accounts — never mid-settlement (**OPERATIONS §3**) — so
this window is the one place inside an offer where stopping still costs nothing.

And the code itself never survives the exchange: the transcript records `«login code»`, never the
digits.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.server.config import get_settings
from app.server.infra.telegram import AccountCredential, PinnedPeer, VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import selling
from tests.conftest import SELL_PHONE, TGLION_PEER

pytestmark = pytest.mark.asyncio

#: What the fake account's own service chat hands over when the buyer asks.
CODE = "12345"


@pytest.fixture()
def fake(data_dir: Path):
    gateway = FakeGateway()
    set_gateway(gateway)
    gateway.set_account(SELL_PHONE, outcome=VerifyOutcome.ALIVE)
    gateway.add_chat(TGLION_PEER, handle="@TGLionAPI_bot")
    yield gateway
    set_gateway(None)


async def _read_otp(
    gateway,
    *,
    steps: int = 1,
    should_cancel=None,
    delay: float = 0.01,
    acknowledged: bool = True,
):
    """Run just the `read_otp` step against the fake, with the hold under our control.

    `acknowledged` stands in for the buyer having said, in its own words, that it has the
    number — normally set by an earlier `await` in the script. A code is not read without
    it, so the default is True and the exception is the test that proves the guard.
    """
    seller = await gateway.seller_session("10000000000", Path("seller.session"))
    account_client = await gateway.account_session(
        AccountCredential(
            phone=SELL_PHONE,
            session_path=Path("account.session"),
            api_id=1,
            api_hash="h",
            device_fingerprint={},
        )
    )
    interpreter = selling.DialogueInterpreter(
        seller,
        account_client,
        PinnedPeer(peer_id=TGLION_PEER, handle="@TGLionAPI_bot"),
        # Only `code_attempts`/`code_wait_seconds` are read off the buyer, and the step below
        # overrides both — so the dialogue is exercised without a database row.
        SimpleNamespace(code_attempts=1, code_wait_seconds=1),
        dry_run=False,
        should_cancel=should_cancel,
    )
    interpreter.buyer_acknowledged = acknowledged
    await interpreter.run(
        [{"step": "read_otp", "attempts": 1, "wait_s": 1, "delay_s": delay}] * steps,
        SELL_PHONE,
    )
    return interpreter


def _texts(interpreter) -> list[str]:
    return [entry["text"] for entry in interpreter.transcript]


def _sent_codes(gateway) -> int:
    return sum(1 for _peer, text in gateway.sent if text == CODE)


async def test_the_default_hold_is_one_second(fake) -> None:
    assert get_settings().otp_submit_delay_seconds == 1.0


async def test_the_code_is_held_and_then_submitted(fake) -> None:
    interpreter = await _read_otp(fake)
    texts = _texts(interpreter)

    held = next(i for i, t in enumerate(texts) if "holding it" in t)
    sent = next(i for i, t in enumerate(texts) if t == "«login code»")
    assert held < sent, "captured and held first, submitted second"
    assert _sent_codes(fake) == 1, "and it does reach the buyer"
    assert interpreter.otp_submitted is True


async def test_a_stop_during_the_hold_keeps_the_code_from_the_buyer(fake) -> None:
    """The account is not handed over: the buyer never sees the code."""
    interpreter = await _read_otp(fake, should_cancel=lambda: True)
    texts = _texts(interpreter)

    assert _sent_codes(fake) == 0, "nothing was submitted"
    assert "«login code»" not in texts
    assert any("cancelled while holding" in t for t in texts), "and the trail says why"
    assert interpreter.otp_submitted is False


async def test_the_same_code_is_never_submitted_twice(fake) -> None:
    """One code, one submission — whatever the script asks for."""
    interpreter = await _read_otp(fake, steps=2)

    assert _sent_codes(fake) == 1
    assert any("already submitted" in t for t in _texts(interpreter))


async def test_no_code_is_read_until_the_buyer_says_it_has_the_number(fake) -> None:
    """A buyer that has not acknowledged the number is not sent a login code.

    `await` is satisfied by *any* reply, not by the `kind` it names, so a refusal used to
    carry the script straight into the hand-over. On 2026-09-01 TG GET — left in its
    withdraw flow — answered the first live number with "Sorry, this is not a valid address
    USDT", and only Telegram declining to produce a code for a login nobody attempted kept
    the account. The hold above is the last moment being wrong is free; this is the moment
    before it.
    """
    interpreter = await _read_otp(fake, acknowledged=False)
    texts = _texts(interpreter)

    assert _sent_codes(fake) == 0, "the buyer never sees a code it did not ask for"
    assert "«login code»" not in texts
    assert interpreter.otp_submitted is False
    assert interpreter.otp_attempts == 0, "and the rate-limited read is not spent either"
    assert any("has not said it has the number" in t for t in texts), "the trail says why"


async def test_the_code_never_reaches_the_transcript(fake) -> None:
    interpreter = await _read_otp(fake)

    assert CODE not in "\n".join(_texts(interpreter)), "the digits are never written down"
    assert "«login code»" in _texts(interpreter), "only that a code was sent"


async def test_a_dialogue_step_may_set_its_own_hold(fake) -> None:
    """`delay_s` on the step wins over the global default, so a buyer that needs a different
    pause is data rather than a branch."""
    interpreter = await _read_otp(fake, delay=0.25)

    assert any("holding it 0.25s" in t for t in _texts(interpreter))


# --- the floor -----------------------------------------------------------------------------


async def test_the_hold_has_a_floor(fake) -> None:
    """Half a second, whatever the setting says.

    Two reasons, and the second is the operator's. A code that has not been submitted is an
    account that has not been handed over, so the hold is the last moment at which stopping is
    still free (**D44**) — and a zero-second hold is no moment at all. And a bot sent a
    six-digit code in the same instant it asked for one is not behaving like the person these
    buyers believe they are dealing with; half a second of thinking reads as somebody typing.
    """
    assert selling.MIN_OTP_HOLD_SECONDS == 0.5


async def test_setting_the_delay_to_zero_still_holds_the_floor(fake) -> None:
    """The setting is the operator's. The floor under it is not theirs to remove."""
    import time

    from app.server.infra.db import session_scope
    from app.server.services import app_settings

    with session_scope() as session:
        app_settings.set_value(session, "otp_submit_delay_seconds", 0)
    app_settings.reset_cache()

    seller = await fake.seller_session("10000000000", Path("seller.session"))
    account_client = await fake.account_session(
        AccountCredential(
            phone=SELL_PHONE,
            session_path=Path("account.session"),
            api_id=1,
            api_hash="h",
            device_fingerprint={},
        )
    )
    interpreter = selling.DialogueInterpreter(
        seller,
        account_client,
        PinnedPeer(peer_id=TGLION_PEER, handle="@TGLionAPI_bot"),
        SimpleNamespace(code_attempts=1, code_wait_seconds=1),
        dry_run=False,
    )
    interpreter.buyer_acknowledged = True

    started = time.monotonic()
    # No `delay_s` in the step, so the setting decides — and the floor decides the setting.
    await interpreter.run([{"step": "read_otp", "attempts": 1, "wait_s": 1}], SELL_PHONE)
    elapsed = time.monotonic() - started

    assert interpreter.otp_submitted is True
    assert elapsed >= 0.5, f"the code went out after {elapsed:.2f}s, with no time to stop it"
    assert any("holding it 0.5s" in t for t in _texts(interpreter))


async def test_a_dialogue_that_names_its_own_hold_is_taken_at_its_word(fake) -> None:
    """A buyer's script is data (**D17**). The floor guards the setting, not the rulebook —
    which is also what lets this suite run a hundred dialogues without waiting a minute."""
    import time

    started = time.monotonic()
    interpreter = await _read_otp(fake, delay=0)

    assert interpreter.otp_submitted is True
    assert time.monotonic() - started < 0.5
