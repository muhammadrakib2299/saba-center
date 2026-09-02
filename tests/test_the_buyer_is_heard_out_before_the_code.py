"""A bot's first message is not always its answer, and the code waits for the answer.

`await_reply` returns the moment one message arrives. TG GET's first message after a number
is **"🔄 Processing, please wait..."**; the acknowledgement — *"- Account received - Number •
+351964263327 - Price ( 0.65 )"* — comes a beat later. Returning on the first one meant the
script walked past the acknowledgement it was waiting for and stopped at the door with the
sale still there for the taking (+351964263327, 2026-09-01).

So the two waits that stand in front of the login code — `code_requested` and `received` —
listen until the buyer says, in its **own** markers, that it has the number, or until their
own timeout. Every other wait still returns on the first reply: `prompt` only asks whether
the bot answered at all, and making it patient would add its full timeout to every run.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from app.server.infra.telegram import PinnedPeer
from app.server.infra.telegram.gateway import Message
from app.server.services import selling

pytestmark = pytest.mark.asyncio

PEER = PinnedPeer(peer_id=7727979280, handle="@tg_get2_bot")
PHONE = "351964263327"

#: Word for word what the bot sent on 2026-09-01.
INTERIM = "\U0001f504 Processing, please wait..."
RECEIVED = (
    "- Account received \n- Number • +351964263327 [ \U0001f1f5\U0001f1f9 ] \n"
    "- Price ( 0.65 )\n! Account will be automatically verified after 3600 seconds •"
)


class DripSeller:
    """A buyer that answers one message per `await_reply`, the way a real one does."""

    def __init__(self, script: list[str]) -> None:
        self.script = list(script)
        self.sent: list[str] = []
        self._next_id = 100

    async def send(self, peer, text):
        self.sent.append(text)
        self._next_id += 1
        return Message(id=self._next_id, peer_id=peer.peer_id, text=text, at="", outgoing=True)

    async def await_reply(self, peer, after_id: int, timeout_s: int):
        if not self.script:
            return []
        self._next_id += 1
        return [Message(id=self._next_id, peer_id=peer.peer_id, text=self.script.pop(0), at="")]


class EditingSeller:
    """TG GET to the letter: one message, edited from placeholder into answer.

    The id never changes — that is what an edit is — so a reader that remembers ids alone
    never reads the second text.
    """

    def __init__(self, placeholder: str, answer: str) -> None:
        self.placeholder = placeholder
        self.answer = answer
        self.sent: list[str] = []
        self.calls = 0
        self._id = 500

    async def send(self, peer, text):
        self.sent.append(text)
        return Message(id=self._id, peer_id=peer.peer_id, text=text, at="", outgoing=True)

    async def await_reply(self, peer, after_id: int, timeout_s: int):
        self.calls += 1
        text = self.placeholder if self.calls == 1 else self.answer
        return [Message(id=self._id + 1, peer_id=peer.peer_id, text=text, at="")]


class NoCode:
    """An account whose service chat never produces a login code.

    It answers both readers the run uses: the chat is empty, and no update ever comes.
    """

    def __init__(self) -> None:
        self.asked = 0
        self.chat_reads = 0

    async def wait_for_login_code(self, wait_s: int):
        self.asked += 1
        return None

    async def recent_login_code(self, max_age_s: int):
        self.chat_reads += 1
        return None

    async def service_chat_state(self):
        from app.server.infra.telegram.gateway import ServiceChatState

        return ServiceChatState()


def _interpreter(seller, account_client):
    return selling.DialogueInterpreter(
        seller,
        account_client,
        PEER,
        SimpleNamespace(code_attempts=1, code_wait_seconds=1),
        dry_run=False,
    )


SCRIPT = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 5},
    {"step": "read_otp", "attempts": 1, "wait_s": 1, "delay_s": 0.01},
]


async def test_an_interim_message_does_not_end_the_wait() -> None:
    """ "Processing, please wait..." is chatter; the wait is for the acknowledgement."""
    seller = DripSeller([INTERIM, RECEIVED])
    account = NoCode()
    interpreter = _interpreter(seller, account)

    await interpreter.run(SCRIPT, PHONE)
    texts = [entry["text"] for entry in interpreter.transcript]

    assert INTERIM in texts, "the interim message is still recorded"
    assert RECEIVED in texts, "and the wait went on until the real answer arrived"
    assert interpreter.buyer_acknowledged is True
    assert account.asked == 1, "so the code was read, which is what the sale needs"


async def test_chatter_alone_never_earns_the_code() -> None:
    """A buyer that never says it has the number is never sent one."""
    seller = DripSeller([INTERIM, INTERIM])
    account = NoCode()
    interpreter = _interpreter(seller, account)

    await interpreter.run(SCRIPT, PHONE)
    texts = [entry["text"] for entry in interpreter.transcript]

    assert interpreter.buyer_acknowledged is False
    assert account.asked == 0, "the rate-limited read is not spent on a maybe"
    assert interpreter.otp_submitted is False
    assert any("has not said it has the number" in t for t in texts)


async def test_a_refusal_is_not_an_acknowledgement() -> None:
    """The reply that started all this: a number read as a wallet address."""
    seller = DripSeller(["Sorry, this is not a valid address USDT"])
    account = NoCode()
    interpreter = _interpreter(seller, account)

    await interpreter.run(SCRIPT, PHONE)

    assert interpreter.buyer_acknowledged is False
    assert account.asked == 0
    assert interpreter.otp_submitted is False


async def test_an_edited_placeholder_is_read_as_the_answer() -> None:
    """The way TG GET actually answers, watched live on 2026-09-01 at 08:35.

    One bubble, two texts: "🔄 Processing, please wait..." edited into "The code sent to
    number +351964263327". Remembering the id alone would read the placeholder, never the
    answer, and let a good sale time out.
    """
    seller = EditingSeller(INTERIM, "\U0001f1f5\U0001f1f9 The code sent to number +351964263327")
    account = NoCode()
    interpreter = _interpreter(seller, account)

    await interpreter.run(SCRIPT, PHONE)
    texts = [entry["text"] for entry in interpreter.transcript]

    assert INTERIM in texts, "the placeholder was read"
    assert any("The code sent to number" in t for t in texts), "and so was the edit over it"
    assert interpreter.buyer_acknowledged is True
    assert account.asked == 1, "which is what lets the code be read at all"


async def test_a_prompt_wait_still_returns_on_the_first_reply() -> None:
    """`/start` must not cost its own timeout: any answer proves the bot is there."""
    seller = DripSeller(["Welcome to the account receiving bot!", INTERIM])
    interpreter = _interpreter(seller, NoCode())

    await interpreter.run(
        [
            {"step": "send", "text": "/start"},
            {"step": "await", "kind": "prompt", "timeout_s": 30},
        ],
        PHONE,
    )
    texts = [entry["text"] for entry in interpreter.transcript]

    assert "Welcome to the account receiving bot!" in texts
    assert INTERIM not in texts, "it stopped at the first reply, as it always did"


class SilentSeller:
    """A buyer with nothing to say and no clock: every wait comes back empty at once.

    The in-memory Telegram the suite runs against behaves exactly like this once its
    script has been read.
    """

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.asked: list[int] = []
        self._next_id = 900

    async def send(self, peer, text):
        self.sent.append(text)
        self._next_id += 1
        return Message(id=self._next_id, peer_id=peer.peer_id, text=text, at="", outgoing=True)

    async def await_reply(self, peer, after_id: int, timeout_s: int):
        self.asked.append(timeout_s)
        return []


async def test_a_buyer_with_nothing_to_say_costs_no_wall_clock() -> None:
    """An empty wait is a whole slice spent, and is charged as one without a clock.

    A patient wait re-asks the transport every five seconds until its timeout. Against a
    transport that answers "nothing" at once — the fake, a drained script — the loop used
    to spin for the full timeout in real time: 60 to 180 s per wait, and CI's suite went
    from six minutes to twenty-three on 2026-09-01.
    """
    seller = SilentSeller()
    interpreter = _interpreter(seller, NoCode())

    started = time.monotonic()
    await interpreter.run(
        [
            {"step": "submit_account"},
            {"step": "await", "kind": "received", "timeout_s": 120},
        ],
        PHONE,
    )
    elapsed = time.monotonic() - started
    texts = [entry["text"] for entry in interpreter.transcript]

    assert elapsed < 2, f"a silent buyer must not be waited for in real time ({elapsed:.1f}s)"
    assert seller.asked == [5] * 24, "each five-second slice of the 120 s was asked for once"
    assert any("no reply within 120s" in t for t in texts)
    assert interpreter.buyer_acknowledged is False
