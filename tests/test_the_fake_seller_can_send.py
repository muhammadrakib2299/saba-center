"""The conversation drawer's composer is part of the Telegram port, and the fake has it.

``send_chat_message`` existed only on the Telethon session; the fake gateway answered the
composer with an ``AttributeError`` through the lock wrapper, and the drawer with a 500, in
every run routed at the in-memory Telegram.
"""

from __future__ import annotations

from app.server.infra.telegram.fake import FakeGateway, FakeSellerSession
from app.server.infra.telegram.gateway import ChatMessage, SellerSession


async def test_the_fake_session_is_a_seller_session_and_sends() -> None:
    gateway = FakeGateway()
    session = FakeSellerSession(gateway, "8801700000001")
    assert isinstance(session, SellerSession)

    sent = await session.send_chat_message(42, "bot", text="hello", handle="some_bot")

    assert isinstance(sent, ChatMessage)
    assert sent.outgoing and sent.text == "hello"
    assert (42, "hello") in gateway.sent
    assert [m.text for m in await session.read(42, "bot")] == ["hello"]
