"""A number reaches a buyer the way a person types it: ``+`` and the digits.

Reported by the operator on 2026-09-01, mid-run against TG GET:

    ❌ | The number you sent is not a phone number, you must use a valid phone number.
    Number : 5592981390291

``accounts.phone`` stores E.164 **digits with no plus** — that is the account's identity
(**B1**) and it is deliberate — and `submit_account` fell back to it, so the identity went
out on the wire. Every completed sale in this system had gone through the hand-sale drawer,
which copies ``+{phone}``, so the automated path was the only one that ever sent the bare
digits and the only one a buyer refused.

The evidence had been in the file since **Q6** was closed on 2026-08-25: its own capture
shows the operator typing ``+18733740378`` into TG-Lion. The note under it — "the bare number
as plain text" — meant *text rather than a button*, and the code read "bare" as "without the
plus".
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Transcript
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from app.server.services.importing import Importer
from tests.conftest import SELL_PHONE as PHONE
from tests.conftest import TGGET_PEER, TGLION_PEER, make_pair, safe_mode_off

E164 = f"+{PHONE}"


def _token(phones: list[str], buyer: str = "tglion") -> str:
    with session_scope() as session:
        buyers_service.get_buyer(session, buyer).live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key=buyer, phones=phones)
    return token


def _sent(fake) -> list[str]:
    return [text for _peer, text in fake.sent]


# ------------------------------------------------------------------ the wire form


@pytest.mark.asyncio
async def test_a_live_run_sends_the_number_with_its_plus(selling_world, monkeypatch) -> None:
    """The exact thing TG GET refused."""
    safe_mode_off(monkeypatch)
    selling_world.chat(TGLION_PEER).replies = {
        "/sell": ["Send phone number"],
        PHONE: [f"[🇪🇸]-Send Code {E164}"],
        "12345": [f"🎉 Congrats {E164} Add 0.70$"],
    }

    await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    sent = _sent(selling_world)
    assert E164 in sent, f"the number must go over in E.164; sent {sent}"
    assert PHONE not in sent, "and never as the bare storage identity"


@pytest.mark.asyncio
async def test_tg_get_gets_the_same_form(selling_world, monkeypatch) -> None:
    """Both bots, one rule (asked for by the operator). TG GET takes the account with no
    command at all, so the number *is* the first thing it ever sees."""
    safe_mode_off(monkeypatch)
    selling_world.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    selling_world.chat(TGGET_PEER).replies = {
        PHONE: [f"The code sent to number {E164}"],
        "12345": [f"📥 - Account received - Number • {E164} [ 🇪🇸 ] - Price ( 0.55 ) !"],
    }
    with session_scope() as session:
        selling.seed_markers(session, buyers_service.get_buyer(session, "tg_get2"))

    await selling.run_offers(
        buyer_key="tg_get2",
        phones=[PHONE],
        dry_run=False,
        confirm_token=_token([PHONE], "tg_get2"),
    )

    assert E164 in _sent(selling_world)
    assert PHONE not in _sent(selling_world)


@pytest.mark.asyncio
async def test_the_transcript_records_what_was_actually_sent(selling_world, monkeypatch) -> None:
    """The transcript is evidence a person reads against the buyer's own chat. If it says
    something other than what went over, it is worse than no transcript."""
    safe_mode_off(monkeypatch)
    selling_world.chat(TGLION_PEER).replies = {"/sell": ["Send phone number"]}

    await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    with session_scope() as session:
        row = session.scalar(select(Transcript))
        assert row is not None
        out = [entry["text"] for entry in row.messages if entry["direction"] == "out"]
    assert E164 in out


@pytest.mark.asyncio
async def test_a_dialogue_may_still_ask_for_the_bare_digits(selling_world, monkeypatch) -> None:
    """Buyers are data, not code (**D17**). The default is E.164; a buyer that genuinely wants
    the digits is one `{"text": "{phone}"}` away, and no new branch."""
    safe_mode_off(monkeypatch)
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        buyer.dialogue = [{"step": "submit_account", "text": "{phone}"}, {"step": "classify"}]
    selling_world.chat(TGLION_PEER).default_reply = ["ok"]

    await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    assert PHONE in _sent(selling_world)
    assert E164 not in _sent(selling_world)


@pytest.mark.asyncio
async def test_a_dry_run_still_sends_no_number_in_either_form(selling_world) -> None:
    selling_world.chat(TGLION_PEER).replies = {"/sell": ["Send phone number"]}

    outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

    assert outcome.offers[0].verdict is Verdict.REHEARSED
    assert _sent(selling_world) == ["/sell"], "only the entry command is rehearsed"


# ------------------------------------- and the guard that reads the transcript back


def test_the_hand_over_is_detected_whatever_the_formatting() -> None:
    """`_was_submitted` decides whether a failed offer may go back to `sellable` or has to be
    held because the buyer may have the account. It compared the transcript to the *stored*
    identity, so the plus alone would have made every mid-run failure read as "never sent"."""
    assert selling._was_submitted([{"direction": "out", "text": E164}], PHONE)
    assert selling._was_submitted([{"direction": "out", "text": PHONE}], PHONE)
    assert selling._was_submitted([{"direction": "out", "text": f"sell {E164} please"}], PHONE)
    assert not selling._was_submitted([{"direction": "out", "text": "/sell"}], PHONE)
    assert not selling._was_submitted([{"direction": "in", "text": E164}], PHONE), (
        "the buyer saying the number back is not us sending it"
    )


@pytest.mark.asyncio
async def test_an_offer_that_fails_after_the_plus_form_went_over_is_held(
    selling_world, monkeypatch, tmp_path
) -> None:
    """The end-to-end consequence: with the plus in place, a failure after the hand-over must
    still park the account rather than return it to the pool."""
    safe_mode_off(monkeypatch)
    selling_world.chat(TGLION_PEER).replies = {
        "/sell": ["Send phone number"],
        PHONE: [f"[🇪🇸]-Send Code {E164}"],
    }

    async def explode(timeout_s):
        raise RuntimeError("the exit dropped mid-read")

    original = selling_world.account_session

    async def wired(credential):
        client = await original(credential)
        client.wait_for_login_code = explode
        return client

    monkeypatch.setattr(selling_world, "account_session", wired)

    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    assert outcome.offers[0].verdict is Verdict.FAILED
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        assert account.availability is Availability.HELD
        assert "after the number was sent" in (account.held_reason or "")


@pytest.mark.asyncio
async def test_every_seeded_dialogue_hands_the_number_over_the_same_way(
    selling_world, tmp_path
) -> None:
    """No buyer is left on the old form. Read off the seeds rather than asserted per buyer, so
    a buyer added later is covered by the same rule."""
    source = tmp_path / "one-more"
    make_pair(source, "963992400915")
    Importer().run(source)
    with session_scope() as session:
        account = inventory.get_account(session, "963992400915")
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )
        submitters = [
            (buyer.key, step)
            for buyer in buyers_service.list_buyers(session)
            for step in (buyer.dialogue or [])
            if str(step.get("step")) == "submit_account"
        ]

    assert submitters, "the seeded buyers still submit an account"
    for key, step in submitters:
        assert "text" not in step, (
            f"{key} overrides the submission text; it would bypass the E.164 default"
        )
