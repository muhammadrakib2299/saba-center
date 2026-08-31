"""A run publishes where it is, in the buyer's own order.

The buyer sets the pace, and the order is not the obvious one: the number goes over, **then the
buyer asks for the login code**, then the code is sent, and only *then* does "Account received"
come back. "Account received" is a later answer, not the reply to submitting a number — §77 lost
a live run to exactly that assumption, reading the OTP before anyone had asked for it.

So the dialogue publishes its position as it walks the script, and these tests pin the order it
publishes, and the one thing that must never appear in the evidence it leaves: the code itself.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import OfferStage
from app.server.infra.db import session_scope
from app.server.infra.models import Offer, Transcript
from app.server.services import buyers as buyers_service
from app.server.services import selling, settlement
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE, TGLION_PEER

pytestmark = pytest.mark.asyncio

CSRF = {"X-Requested-With": "tg-sell"}

#: TG-Lion's real shapes: the imperative code request (§77), then the receipt.
CODE_REQUEST = f"[🇸🇷]-Send Code +{SELL_PHONE}"
RECEIPT = f"Account Received completed-[ 🇸🇷 ]\n• Number: +{SELL_PHONE}\n• Sell price: 0.70 USD ✓"
#: What the fake account's service chat hands over when the buyer asks.
LOGIN_CODE = "12345"


def _script_the_buyer(fake) -> None:
    """The bot's side of the whole exchange, keyed on what we send it."""
    fake.chat(TGLION_PEER).replies = {
        "/sell": ["Send phone number"],
        SELL_PHONE: [CODE_REQUEST],
        LOGIN_CODE: [RECEIPT],
    }


async def _run_live(monkeypatch, phones=None):
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    phones = phones or [SELL_PHONE]
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=token
    )


async def test_the_stages_follow_the_buyers_order(selling_world, monkeypatch) -> None:
    """Submitted → the buyer asks → the code goes → *then* the receipt."""
    _script_the_buyer(selling_world)

    seen: list[str] = []
    original = selling._stage_writer

    def spy(offer_id: int):
        write = original(offer_id)

        def wrapped(stage, transcript):
            seen.append(str(stage))
            write(stage, transcript)

        return wrapped

    monkeypatch.setattr(selling, "_stage_writer", spy)

    await _run_live(monkeypatch)

    def at(stage: OfferStage) -> int:
        assert str(stage) in seen, f"{stage} was never published — saw {seen}"
        return seen.index(str(stage))

    # The order the buyer imposes, and the whole point of §77.
    assert at(OfferStage.SUBMITTING_NUMBER) < at(OfferStage.AWAITING_OTP_REQUEST)
    assert at(OfferStage.AWAITING_OTP_REQUEST) < at(OfferStage.OTP_REQUESTED)
    assert at(OfferStage.OTP_REQUESTED) < at(OfferStage.READING_CODE)
    assert at(OfferStage.READING_CODE) < at(OfferStage.CODE_SENT)
    assert at(OfferStage.CODE_SENT) < at(OfferStage.ACCOUNT_RECEIVED), (
        "the receipt is a later answer, never the reply to submitting a number"
    )


async def test_the_login_code_never_reaches_the_transcript(selling_world, monkeypatch) -> None:
    """The transcript is evidence an operator and a reviewer both read. The code is the one
    thing in the exchange that must not survive it."""
    _script_the_buyer(selling_world)

    await _run_live(monkeypatch)

    with session_scope() as session:
        row = session.scalar(select(Transcript))
        assert row is not None
        text = "\n".join(entry.get("text", "") for entry in row.messages)

    assert "«login code»" in text, "the hand-over is recorded"
    assert LOGIN_CODE not in text, "but never the code itself"


async def test_the_offer_ends_on_a_stage_and_keeps_its_timeline(selling_world, monkeypatch) -> None:
    _script_the_buyer(selling_world)

    await _run_live(monkeypatch)

    with session_scope() as session:
        offer = session.scalar(select(Offer))
        assert offer is not None
        assert offer.stage is OfferStage.DONE
        assert offer.stage_at is not None
        row = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        assert row is not None and len(row.messages) > 1, "one transcript, written as it went"


async def test_the_live_view_reports_the_separate_states(
    client, selling_world, monkeypatch
) -> None:
    """`stage`, `state`, `verdict` and the money are different questions, and the live view
    answers them separately rather than collapsing them into one status."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _script_the_buyer(selling_world)

    outcome = await _run_live(monkeypatch)

    body = client.get(f"/api/v1/sell/runs/{outcome.run_id}/live").json()
    assert body["id"] == outcome.run_id
    assert body["offers"], "the run's accounts are listed"

    offer = body["offers"][0]
    assert offer["stage"] == "done"
    assert offer["state"], "the ledger's lifecycle is its own field"
    assert offer.get("timeline"), "the transcript is the timeline"
    assert LOGIN_CODE not in str(offer["timeline"]), "still no code, over the wire"
