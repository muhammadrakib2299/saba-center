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

And what the §239–§243 review corrected in it:

* **a read that failed is not a silence** (finding 1) — the gateway returned `[]` for both, so
  a dropped exit ended the run and blamed Telegram;
* **a code sitting in the chat is never called silence** (finding 14) — the window measured
  only the time inside `wait_for_login_code`;
* **the script runs on after the hand-over** (finding 5) — the early stop was the pre-hand-over
  one, so the buyer's own late verdict was never read and landed against the next number.
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer
from app.server.infra.telegram.fake import FakeAccountSession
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


async def test_a_chat_that_could_not_be_read_decides_nothing(selling_world, monkeypatch) -> None:
    """Finding 1. `_telegram_wrote_since` promised that an unreadable chat earns the other
    attempts and could never deliver it: the gateway swallowed everything `get_messages`
    throws and returned an empty list, so a failed read arrived as *silence*. One residential
    SOCKS5 exit resetting the DC mid-read — the 2026-09-02 condition the call site cites —
    ended the read after one listen and wrote *the login code never reached this account's
    Telegram* on the row: a claim about Telegram made from a failed read of our own socket.
    """
    _the_buyer_asks_and_no_code_comes(
        selling_world,
        service_chat=ServiceChatState(unreadable=True, error="0 bytes read on a total of 8"),
    )

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 3, "an unreadable chat is not evidence of silence"
    offer = outcome.offers[0]
    said = [line["text"] for line in offer.transcript if line["direction"] == "system"]
    assert any("could not be read" in text for text in said)
    with session_scope() as session:
        row = session.scalar(select(Offer))
        assert row is not None and row.error_detail != NEVER_CAME
        account = inventory.get_account(session, SELL_PHONE)
        assert NEVER_CAME not in (account.notes or "")


async def test_a_code_sitting_in_the_chat_is_never_called_silence(
    selling_world, monkeypatch
) -> None:
    """Finding 14's sharpest case. The window is `attempt × wait` plus 15 seconds of documented
    *clock skew* slack, and everything between the buyer's acknowledgement and the first listen
    sits outside it. So a code delivered 60 seconds ago, just outside
    `login_code_recent_seconds`, read as *nothing arrived* and the run stopped with the code
    sitting in the chat — the regression the *same two calls, same order* fix was written to
    prevent.
    """
    _the_buyer_asks_and_no_code_comes(
        selling_world,
        service_chat=ServiceChatState(newest_age_s=60, code_age_s=60, messages_seen=1),
    )

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 3, "Telegram wrote a code here; that is not silence"
    with session_scope() as session:
        row = session.scalar(select(Offer))
        assert row is not None and row.error_detail != NEVER_CAME
    assert outcome.offers[0].verdict is Verdict.UNKNOWN


async def test_the_script_runs_on_after_the_number_is_already_over(
    selling_world, monkeypatch
) -> None:
    """Finding 5. `code_never_came` took the `no_code_is_coming` break, whose own comment
    justifies itself with *"Nothing was handed over here"* — true of the buyer's words before
    `submit_account`, false of a verdict reached after it. Everything left in the script was
    skipped, so the buyer's own answer a minute later was never read: §239's duplicate filing
    could not fire, and the reply landed inside the **next** account's await window instead.
    """
    _the_buyer_asks_and_no_code_comes(selling_world, service_chat=ServiceChatState())

    # The buyer answers while we are listening for the code — which is to say **after**
    # `submit_account`, which is the whole difference between this and `no_code_is_coming`.
    async def answer_while_we_listen(self, timeout_s: int) -> None:
        selling_world.calls.append(("wait_for_login_code", SELL_PHONE))
        selling_world.chat(TGLION_PEER).unprompted.append("👎 Number already exists")
        return None

    monkeypatch.setattr(FakeAccountSession, "wait_for_login_code", answer_while_we_listen)

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert _listens(selling_world) == 1, "§241's saving is kept"
    assert outcome.offers[0].verdict is Verdict.DUPLICATE, "and the buyer's verdict is read"
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DUPLICATE, "filed at once (§239)"
