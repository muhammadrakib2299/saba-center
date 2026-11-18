"""A wait hears what the buyer says to it, not an edit of an older bubble.

Found by the audit of 2026-11-18 (finding 4, `bugs.md`, 2026-11-18). The real seller session's
`await_reply` listens for new messages **and edits** from the bot, because TG GET answers by
editing: its *Processing, please wait* placeholder becomes the code request (2026-09-01). It
heard every edit the bot made, of any bubble — and the bot edits old ones: the receipt of the
number before this one becomes its spam refusal a minute later (**D62**). That edit landed
inside this number's wait and was handed to the dialogue as this wait's answer.

The history fallback beside it has always kept the bound (`m.id >= after_id`); the listener
now keeps the same one. These tests drive the real `TelethonSellerSession.await_reply` with
only Telethon's client replaced: the handlers it registers are the ones fired here.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from telethon import events

from app.server.infra.telegram import PinnedPeer
from app.server.infra.telegram.telethon_gateway import TelethonSellerSession

PEER = PinnedPeer(peer_id=7727979280)
#: The message the wait answers — the number this offer just sent.
NUMBER_ID = 100


class _Client:
    """Just enough of a Telethon client for `await_reply`: handlers, and an empty history."""

    def __init__(self) -> None:
        self.handlers: list[tuple] = []

    def add_event_handler(self, handler, event) -> None:
        self.handlers.append((handler, event))

    def remove_event_handler(self, handler, event) -> None:
        self.handlers.remove((handler, event))

    async def get_messages(self, _target, **_kwargs):
        return []

    async def fire(self, kind, message_id: int, text: str) -> None:
        """Deliver one event of exactly ``kind`` (an edit is a subclass of a new message)."""
        message = SimpleNamespace(id=message_id, message=text, date="", reply_markup=None)
        for handler, event in list(self.handlers):
            if type(event) is kind:
                await handler(SimpleNamespace(message=message))


async def _listen(client: _Client, deliver) -> list[int]:
    session = TelethonSellerSession(client)
    waiting = asyncio.create_task(session.await_reply(PEER, NUMBER_ID, 1))
    await asyncio.sleep(0)  # the wait registers its handlers
    await deliver()
    return [m.id for m in await waiting]


async def test_an_edit_of_a_bubble_from_before_the_wait_is_not_its_answer():
    """The number before this one is refused by an edit of its receipt, inside this wait."""
    client = _Client()

    async def deliver():
        await client.fire(events.MessageEdited, 90, "Number +447932325217 rejected due to spam!")
        await client.fire(events.NewMessage, 101, "The code sent to number +5354852174 /cancel")

    assert await _listen(client, deliver) == [101]


async def test_an_edit_of_this_offers_own_bubble_is_heard():
    """TG GET's placeholder, edited into the code request: the reason edits are heard at all."""
    client = _Client()

    async def deliver():
        await client.fire(events.MessageEdited, 101, "The code sent to number +5354852174 /cancel")

    assert await _listen(client, deliver) == [101]
