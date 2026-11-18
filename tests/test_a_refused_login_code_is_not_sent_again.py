"""A mini-app buyer that turns a login code down is sent a fresh one, not the same one again.

NewOne Receiver answers a code it cannot use with ``phone_code_invalid`` or
``phone_code_expired``. The run asked for a fresh code (``resend-code``) and read the
account's chat again — but the newest code in the chat is the refused one until the fresh one
lands, and the chat was read five minutes back. So the refused code was read again, sent
again and refused again, up to ``code_attempts`` times, and the fresh one was never sent: the
offer ended *the buyer refused 2 login code(s)* with the fresh code sitting in the chat.

Now a refused code is never sent again, and after a fresh one is asked for, only a code
newer than the ask is taken (give or take the run's allowance for the two clocks).

The buyer's app is the in-memory one; the account's chat is a stand-in that keeps each code
with the moment it arrived and answers a read by the age it is asked for, as Telegram's does.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.server.domain.states import Verdict
from app.server.infra.miniapp import MiniAppError, set_miniapp
from app.server.infra.miniapp.fake import FakeMiniApp, FakeMiniAppGateway, FakeMiniAppSession
from app.server.infra.telegram import PinnedPeer
from app.server.services.miniapp_selling import run_exchange

PHONE = "5215512340001"
REFUSED, FRESH = "11111", "22222"
PEER = PinnedPeer(peer_id=6507648134, handle="@NewOneReceiverBot")
BUYER = SimpleNamespace(display_name="NewOne Receiver", code_attempts=2, code_wait_seconds=1)


class _Seller:
    async def mini_app_init_data(self, peer) -> str:
        return "blob"


class _Chat:
    """The account's own service chat. A fresh code is pushed when it is listened for after the
    buyer has asked Telegram for one; until then, the chat holds what it held."""

    def __init__(self) -> None:
        self.codes: list[tuple[float, str]] = []
        self.coming: str | None = None

    def arrive(self, code: str, *, ago: float = 0.0) -> None:
        self.codes.append((asyncio.get_running_loop().time() - ago, code))

    async def recent_login_code(self, max_age_s: int) -> str | None:
        now = asyncio.get_running_loop().time()
        for at, code in sorted(self.codes, reverse=True):  # the newest first, as Telegram's
            if now - at <= max_age_s:
                return code
        return None

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        code, self.coming = self.coming, None
        if code is not None:
            self.arrive(code)
        return code

    async def service_chat_state(self):
        return SimpleNamespace(unreadable=False, code_age_s=1, newest_age_s=1)


@pytest.fixture
def buyer_app(monkeypatch):
    """The buyer's app, which takes only the fresh code and records every code it is sent."""
    app = FakeMiniApp()
    set_miniapp(FakeMiniAppGateway(app))
    sent: list[str] = []
    sign_in, resend_code = FakeMiniAppSession.sign_in, FakeMiniAppSession.resend_code

    async def takes_only_the_fresh_code(self, session_uuid, *, phone_code, password, **kwargs):
        sent.append(phone_code)
        if phone_code != FRESH:
            self._record("sign_in", session_uuid, "refused")
            raise MiniAppError("The code is invalid.", error_code="phone_code_invalid")
        return await sign_in(self, session_uuid, phone_code=phone_code, password=password, **kwargs)

    monkeypatch.setattr(FakeMiniAppSession, "sign_in", takes_only_the_fresh_code)
    yield SimpleNamespace(app=app, sent=sent, resend_code=resend_code)
    set_miniapp(None)


def _telegram_sends_the_fresh_code_on_a_resend(buyer_app, monkeypatch, chat: _Chat) -> None:
    async def resend_code(self, session_uuid, *, idempotency_key):
        chat.coming = FRESH
        return await buyer_app.resend_code(self, session_uuid, idempotency_key=idempotency_key)

    monkeypatch.setattr(FakeMiniAppSession, "resend_code", resend_code)


async def _exchange(chat: _Chat):
    return await run_exchange(
        seller_client=_Seller(),
        account_client=chat,
        peer=PEER,
        buyer=BUYER,
        phone=PHONE,
        dry_run=False,
    )


@pytest.mark.asyncio
async def test_the_refused_code_is_not_sent_again_and_the_fresh_one_is(buyer_app, monkeypatch):
    """The refused code is still the newest in the chat when it is read again — the fresh one
    has not landed yet — and it is a second old, well inside the five minutes."""
    chat = _Chat()
    chat.arrive(REFUSED, ago=1)
    _telegram_sends_the_fresh_code_on_a_resend(buyer_app, monkeypatch, chat)

    ex = await _exchange(chat)

    assert buyer_app.sent == [REFUSED, FRESH], "the refused code was sent again"
    assert ex.result.verdict is Verdict.SOLD, ex.result.reason
    verbs = [verb for verb, _ in buyer_app.app.sell_calls]
    assert verbs.count("resend_code") == 1
    assert any("the one the buyer refused" in line["text"] for line in ex.transcript)
    # The code itself is never written down, refused or not.
    assert not any(REFUSED in line["text"] or FRESH in line["text"] for line in ex.transcript)


@pytest.mark.asyncio
async def test_after_a_fresh_code_is_asked_for_an_older_one_is_not_taken(buyer_app, monkeypatch):
    """A code that reached the chat while the buyer was turning the first one down — half a
    minute before the fresh one was asked for, past any difference between the two clocks —
    belongs to an ask that is over. It was never refused, so only its age can tell."""
    chat = _Chat()
    chat.arrive(REFUSED, ago=60)
    refuse = FakeMiniAppSession.sign_in

    async def a_code_lands_during_the_refusal(self, session_uuid, **kwargs):
        if not buyer_app.sent:
            chat.arrive("33333", ago=30)
        return await refuse(self, session_uuid, **kwargs)

    monkeypatch.setattr(FakeMiniAppSession, "sign_in", a_code_lands_during_the_refusal)
    _telegram_sends_the_fresh_code_on_a_resend(buyer_app, monkeypatch, chat)

    ex = await _exchange(chat)

    assert buyer_app.sent == [REFUSED, FRESH], "a code older than the ask was sent"
    assert ex.result.verdict is Verdict.SOLD, ex.result.reason


@pytest.mark.asyncio
async def test_with_no_fresh_code_nothing_more_is_sent(buyer_app, monkeypatch):
    """Telegram sent the fresh code somewhere this app cannot read. The refused one is all the
    chat holds, and it is not tried twice: the offer ends with nothing more handed over."""
    chat = _Chat()
    chat.arrive(REFUSED, ago=1)

    ex = await _exchange(chat)

    assert buyer_app.sent == [REFUSED]
    assert ex.result.verdict is not Verdict.SOLD
    assert ex.code_sent is True, "a code did go to the buyer's app, so the number is held"
