"""The automated run had a weaker login-code reader than the button beside it.

There are two ways to sell in this app and they read the same code from the same place. Only
one of them read it properly.

`verification.read_login_code` — the *Get the login code* button on a hand-sale — asks the
account's own service chat first, falls back to a live update listener, and on a miss says
what the chat actually held. `DialogueInterpreter.read_otp` — the automated run — called only
the listener, three times, and on a miss said *"no login code arrived"*.

A listener fires when Telegram **pushes** a new message. A push that lands while the socket is
down is never delivered. These accounts dial through a residential SOCKS5 exit, and on
2026-09-02 the run's connection to the account's DC was being reset every few seconds — "0
bytes read on a total of 8 expected bytes". TG GET said *"The code sent to number
+963986686412"*, Telegram sent it, and three forty-second waits heard nothing while the code
sat in the chat the whole time. `otp_attempts=3, otp_received=0`.

The operator then sold Brazilian numbers by hand, minutes apart, and the panel said it out
loud: **"It was already waiting in the account's service chat."** Same stock, same exits, same
buyer. The difference was which reader ran.

Nothing downstream needed changing: a receipt still holds the account and settlement still
signs it out (**D29**). The chain simply never reached the receipt, because the code never
reached the buyer.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.server.infra.telegram import PinnedPeer
from app.server.infra.telegram.gateway import Message, ServiceChatState
from app.server.services import selling

pytestmark = pytest.mark.asyncio

PEER = PinnedPeer(peer_id=7727979280, handle="@tg_get2_bot")
PHONE = "5585981665263"

#: Word for word what TG GET sends when it wants the code.
ASKED = "\U0001f1e7\U0001f1f7 The code sent to number +5585981665263\n\n/cancel"


class Buyer:
    """A bot that asks for the code and then says nothing more."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self._id = 100
        self._said = False

    async def send(self, peer, text):
        self.sent.append(text)
        self._id += 1
        return Message(id=self._id, peer_id=peer.peer_id, text=text, at="", outgoing=True)

    async def await_reply(self, peer, after_id: int, timeout_s: int):
        if self._said:
            return []
        self._said = True
        self._id += 1
        return [Message(id=self._id, peer_id=peer.peer_id, text=ASKED, at="")]


class Account:
    """An account whose service chat and update stream can be set independently.

    That separation is the whole point: on the run that failed, the chat held a code and the
    update stream delivered nothing.
    """

    def __init__(self, *, in_chat: str | None = None, pushed: str | None = None, state=None):
        self.in_chat = in_chat
        self.pushed = pushed
        self.state = state or ServiceChatState()
        self.waits = 0
        self.chat_reads: list[int] = []

    async def recent_login_code(self, max_age_s: int):
        self.chat_reads.append(max_age_s)
        return self.in_chat

    async def wait_for_login_code(self, wait_s: int):
        self.waits += 1
        return self.pushed

    async def service_chat_state(self):
        return self.state


SCRIPT = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 5},
    {"step": "read_otp", "attempts": 3, "wait_s": 1, "delay_s": 0},
]


def _run(account: Account, buyer: Buyer | None = None):
    return selling.DialogueInterpreter(
        buyer or Buyer(),
        account,
        PEER,
        SimpleNamespace(code_attempts=3, code_wait_seconds=1),
        dry_run=False,
    )


# --- the fix -----------------------------------------------------------------------------


async def test_a_code_already_in_the_chat_is_used_without_waiting_for_a_push():
    """What the hand-sale calls *"already waiting in the account's service chat"*."""
    account = Account(in_chat="62046")
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)

    assert interpreter.otp_submitted is True, "the code reached the buyer"
    assert account.waits == 0, "and no update wait was spent to find it"
    assert interpreter.otp_received is True


async def test_a_code_the_push_missed_is_still_found_in_the_chat():
    """The run that failed, rebuilt: the chat has it, the update stream never delivers it."""
    account = Account(in_chat=None, pushed=None)
    account.in_chat = None
    interpreter = _run(account)

    # The chat is empty on the first look and fills before the second — a code that arrives
    # while the socket is down, which is exactly what a reset connection produces.
    reads = {"n": 0}
    original = account.recent_login_code

    async def filling(max_age_s: int):
        reads["n"] += 1
        await original(max_age_s)
        return "62046" if reads["n"] > 1 else None

    account.recent_login_code = filling
    await interpreter.run(SCRIPT, PHONE)

    assert interpreter.otp_submitted is True, "found in the chat after the push missed it"
    assert account.waits == 1, "one wait was spent, then the chat answered"


async def test_the_chat_is_asked_with_the_same_freshness_window_as_a_hand_sale():
    """A stale code must not be handed over as this sale's. Same bound, one setting."""
    from app.server.config import get_settings

    account = Account(in_chat="62046")
    await _run(account).run(SCRIPT, PHONE)

    assert account.chat_reads, "the chat was read at all"
    assert set(account.chat_reads) == {get_settings().login_code_recent_seconds}


async def test_a_push_still_works_when_the_chat_has_nothing():
    """The listener is not replaced. It is the second answer, not the only one."""
    account = Account(in_chat=None, pushed="62046")
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)

    assert interpreter.otp_submitted is True
    assert account.waits == 1


# --- and when there is genuinely no code -------------------------------------------------


async def test_a_miss_says_which_of_the_three_things_happened():
    """ "No login code arrived" is not an answer to "why?"."""
    account = Account(
        in_chat=None,
        pushed=None,
        state=ServiceChatState(newest_age_s=30, code_age_s=None, messages_seen=4),
    )
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert interpreter.otp_submitted is False
    assert "not sending login codes to it" in said, "the SMS-delivery case, named"
    # Since §241 the SMS-delivery case is *recognised* rather than waited out: Telegram's
    # newest message predates the listen, so the other two attempts are not spent. The
    # explanation above still says which of the three things happened.
    assert account.waits == 1, "one listen, then the explanation — not three"
    assert "not waiting for the other attempts" in said


async def test_telegram_still_writing_earns_the_other_attempts():
    """A message that landed *during* the listen says the channel is open — a code may yet
    follow — so the buyer's attempts are spent as they were before §241."""
    account = Account(
        in_chat=None,
        pushed=None,
        state=ServiceChatState(newest_age_s=0, code_age_s=None, messages_seen=4),
    )
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)

    assert interpreter.otp_submitted is False
    assert account.waits == 3, "all three attempts, because Telegram is still talking"


async def test_an_empty_service_chat_says_so():
    account = Account(in_chat=None, pushed=None, state=ServiceChatState())
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert "is empty" in said
    assert "has ever been delivered" in said


async def test_a_service_chat_that_could_not_be_read_says_that_instead():
    """*Empty or unreadable* was one sentence for two opposite facts (§244). An empty chat is
    evidence and a failed read is the absence of it, and the run must not act on the second as
    though it were the first."""
    account = Account(
        in_chat=None,
        pushed=None,
        state=ServiceChatState(unreadable=True, error="0 bytes read on a total of 8"),
    )
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert "could not be read" in said
    assert "has ever been delivered" not in said
    assert account.waits == 3, "all three attempts: nothing here proves Telegram was silent"


async def test_a_code_too_old_to_use_is_reported_rather_than_hidden():
    """It *was* delivered. Only the operator knows when the buyer asked, so say the age."""
    account = Account(
        in_chat=None,
        pushed=None,
        state=ServiceChatState(newest_age_s=900, code_age_s=900, messages_seen=2),
    )
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert "A login code did arrive" in said


async def test_an_explanation_that_fails_never_fails_the_offer():
    """The reason is worth having and not worth losing a sale over."""

    class Broken(Account):
        async def service_chat_state(self):
            raise RuntimeError("the exit dropped")

    interpreter = _run(Broken(in_chat=None, pushed=None))
    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert "RuntimeError" in said, "it says the explanation itself failed"
    assert interpreter.otp_submitted is False


# --- the guards that must survive --------------------------------------------------------


async def test_the_chat_is_not_read_until_the_buyer_has_asked():
    """The rate-limited read is not spent on a maybe, and neither is the chat."""

    class Silent(Buyer):
        async def await_reply(self, peer, after_id: int, timeout_s: int):
            return []

    account = Account(in_chat="62046")
    interpreter = _run(account, Silent())

    await interpreter.run(SCRIPT, PHONE)

    assert account.chat_reads == [], "nothing was read"
    assert account.waits == 0
    assert interpreter.otp_submitted is False


async def test_a_dry_run_reads_no_code_at_all():
    """Reading is harmless; a rehearsal still does neither."""
    account = Account(in_chat="62046")
    interpreter = selling.DialogueInterpreter(
        Buyer(),
        account,
        PEER,
        SimpleNamespace(code_attempts=3, code_wait_seconds=1),
        dry_run=True,
    )

    await interpreter.run(SCRIPT, PHONE)

    assert account.chat_reads == []
    assert account.waits == 0
    assert interpreter.otp_submitted is False


async def test_the_code_is_never_written_into_the_transcript():
    """The one thing in this exchange that must not survive it."""
    account = Account(in_chat="62046")
    interpreter = _run(account)

    await interpreter.run(SCRIPT, PHONE)
    said = " ".join(entry["text"] for entry in interpreter.transcript)

    assert "62046" not in said
    assert "«login code»" in said
