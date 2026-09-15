"""A buyer asks for the login code, Telegram sends it somewhere this app cannot read, and the
run used to spend 2½ minutes finding that out — three 40-second listens, a chat read after
each, three nags from the bot — on every such number in the batch.

Run 29 on 2026-09-15 (§241): four numbers, the same fault four times, twelve minutes, nothing
sold. The account's own service chat held nothing newer than hours old the whole time, and
the run read it after every listen and carried on listening anyway.

What these tests hold:

* **one listen is enough when Telegram has written nothing at all** since the buyer asked:
  the read stops, the transcript says so, the row says why, and the run moves on;
* **Telegram still talking earns the other attempts** — a message that is not a code says
  the channel is open, and a code may yet follow;
* **the number stays sellable** with the reason on its note: it is not the number's fault as
  far as this app can prove, and the operator decides.
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.domain.states import Availability, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer
from app.server.infra.telegram.gateway import ServiceChatState
from app.server.services import inventory
from tests.conftest import SELL_PHONE, TGLION_PEER
from tests.test_a_number_the_buyer_already_has_moves_on import _run_live

CODE_REQUEST = f"[🇪🇸]-Send Code +{SELL_PHONE}"
NEVER_CAME = "the login code never reached this account's Telegram"


def _the_buyer_asks_and_no_code_comes(selling_world, **chat) -> None:
    selling_world.chat(TGLION_PEER).replies = {
        "/sell": ["Send phone number"],
        SELL_PHONE: [CODE_REQUEST],
    }
    selling_world.set_account(SELL_PHONE, login_code=None, recent_login_code=None, **chat)


def _listens(selling_world) -> int:
    return len([c for c in selling_world.calls if c[0] == "wait_for_login_code"])


async def test_one_listen_when_telegram_wrote_nothing(selling_world, monkeypatch) -> None:
    _the_buyer_asks_and_no_code_comes(selling_world, service_chat=ServiceChatState())

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 1, "it kept listening for a code that was not coming"
    offer = outcome.offers[0]
    assert offer.verdict is Verdict.UNKNOWN
    said = [line["text"] for line in offer.transcript if line["direction"] == "system"]
    assert any("not waiting for the other attempts" in text for text in said)
    # The explanation still follows, so the operator reads *why* in the timeline.
    assert any("service chat" in text for text in said)
    assert "12345" not in [text for _peer, text in selling_world.sent]

    with session_scope() as session:
        row = session.scalar(select(Offer))
        assert row is not None
        assert row.otp_attempts == 1
        assert not row.otp_received
        assert row.error_detail == NEVER_CAME
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.SELLABLE
        assert account.disposition is None
        assert NEVER_CAME in account.notes


async def test_telegram_still_talking_earns_the_other_attempts(selling_world, monkeypatch) -> None:
    """A message that is not a code — a login notice, a terms update — says Telegram is
    reaching this account, so a code may yet arrive; the buyer's attempts are spent as before."""
    _the_buyer_asks_and_no_code_comes(
        selling_world, service_chat=ServiceChatState(newest_age_s=3, messages_seen=1)
    )

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 3, "TG-Lion's three attempts, as configured"
    assert outcome.offers[0].verdict is Verdict.UNKNOWN
    with session_scope() as session:
        row = session.scalar(select(Offer))
        assert row is not None
        assert row.otp_attempts == 3
        assert row.error_detail == "no marker matched"


async def test_a_code_already_in_the_chat_is_read_and_sent(selling_world, monkeypatch) -> None:
    """The early stop only ever fires on a miss. A code sitting in the chat is handed over
    exactly as before — the path every real sale has taken."""
    _the_buyer_asks_and_no_code_comes(selling_world, service_chat=ServiceChatState())
    selling_world.set_account(SELL_PHONE, recent_login_code="12345")

    await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 0
    assert "12345" in [text for _peer, text in selling_world.sent]
