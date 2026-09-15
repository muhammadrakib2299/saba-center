"""A number the buyer already has is an answer, not a silence.

TG-Lion replies to a number it has seen before with `👎 Number already exists`, and it says so
in the same second the number lands. It has been a `duplicate` **marker** since 2026-09-01, so
the verdict has always been right — but a marker is read by `classify`, at the *end* of the
dialogue, and the dialogue does not end until every wait in it has run out. The run therefore
stood in `await code_requested` for its full ninety seconds waiting to be asked for a login
code the bot had already declined to ask for, once per number, with the rest of the batch
queued behind it. Then it knocked on the settlement door, which refuses a duplicate for this
buyer by configuration (**B8**), and left the offer in `needs_attention` — a row in the review
queue about a number nobody handed over and nobody can act on.

Nothing here changes what a duplicate *means*. The account is untouched, the door stays shut,
and the number is simply spent with that buyer. What changes is when the run finds out.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import AccountDisposition, Availability, Liveness, OfferState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Offer, Sale
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.fake import FakeSellerSession
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from app.server.services.importing import Importer
from tests.conftest import SELL_PHONE, TGLION_PEER, make_pair

pytestmark = pytest.mark.asyncio

#: Verbatim, from the operator's own chats. 137 of these in 90 days across the three buyers.
TGLION_DUPLICATE = "👎 Number already exists"
TGGET_DUPLICATE = "⚠️ ⚠️ Error, the sent number is already registered !⚠️"
BOTSTAR_DUPLICATE = "⚠️ ⚠️ Error, the number is already registered."

SECOND_PHONE = "963992400915"
CODE_REQUEST = f"[🇸🇷]-Send Code +{SECOND_PHONE}"
LOGIN_CODE = "12345"


def _count_await_replies(monkeypatch) -> list[int]:
    """How many times the run went back to listen. One per wait it did not cut short."""
    seen = [0]
    original = FakeSellerSession.await_reply

    async def counted(self, peer, after_id, timeout_s):
        seen[0] += 1
        return await original(self, peer, after_id, timeout_s)

    monkeypatch.setattr(FakeSellerSession, "await_reply", counted)
    return seen


async def _run_live(monkeypatch, phones):
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=token
    )


def _second_sellable_account(tmp_path) -> None:
    source = tmp_path / "second"
    make_pair(source, SECOND_PHONE)
    Importer().run(source)
    with session_scope() as session:
        inventory.record_verification(
            session,
            inventory.get_account(session, SECOND_PHONE),
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )


class TestTheWording:
    """One sentence, three buyers. The event is deliberately the shared half of all three —
    the per-buyer markers stay per-buyer (**D17**), and this is only *what happened*."""

    @pytest.mark.parametrize("text", [TGLION_DUPLICATE, TGGET_DUPLICATE, BOTSTAR_DUPLICATE])
    async def test_every_buyers_wording_reads_as_the_same_event(self, text: str) -> None:
        event = parse_event(text)
        assert event is not None and event.kind is EventKind.DUPLICATE

    async def test_it_names_no_account_because_none_of_them_do(self) -> None:
        """Which is why it is only ever read as the answer to the number just sent, and why
        it can never be mistaken for a message about somebody else's account."""
        event = parse_event(TGLION_DUPLICATE)
        assert event is not None and event.phone == ""


class TestTheRunMovesOn:
    async def test_the_run_stops_listening_the_moment_the_buyer_answers(
        self, selling_world, monkeypatch
    ) -> None:
        """Two waits, two listens: the prompt, then the answer to the number.

        Before this, the second wait was `await code_requested` at 90 seconds, polled in
        five-second slices for an answer that had already arrived — eighteen listens for one
        number, and the next number could not start until they were spent.
        """
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
        }
        listens = _count_await_replies(monkeypatch)

        outcome = await _run_live(monkeypatch, [SELL_PHONE])

        assert outcome.offers[0].verdict is Verdict.DUPLICATE
        assert listens[0] == 2, "it kept listening after the buyer had answered"

    async def test_no_login_code_is_read_or_sent(self, selling_world, monkeypatch) -> None:
        """The account was never handed over, and reading a code spends a rate-limited
        action on a sign-in nobody started."""
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
        }

        await _run_live(monkeypatch, [SELL_PHONE])

        assert not [c for c in selling_world.calls if c[0] == "wait_for_login_code"]
        assert LOGIN_CODE not in [text for _peer, text in selling_world.sent]

    async def test_the_account_is_untouched_and_filed_as_already_sent(
        self, selling_world, monkeypatch
    ) -> None:
        """`signout_on_duplicate` is off for this buyer, and a duplicate is not a sale: no
        sign-out, no sale row. The number goes to the Duplicate tab (§239) — still ours, and
        a release puts it back in the pool for another buyer."""
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
        }

        await _run_live(monkeypatch, [SELL_PHONE])

        with session_scope() as session:
            account = inventory.get_account(session, SELL_PHONE)
            assert account.availability is Availability.QUARANTINED
            assert account.disposition is AccountDisposition.DUPLICATE
            assert session.scalar(select(Sale)) is None
        assert not [c for c in selling_world.calls if c[0] == "log_out"]

    async def test_the_offer_is_finished_rather_than_parked_for_a_person(
        self, selling_world, monkeypatch
    ) -> None:
        """The door's answer to a duplicate at this buyer is fixed by configuration, so
        asking it produced a refusal, a `needs_attention` row and an error in the log for
        something entirely expected. There is no decision here to hold open."""
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
        }

        await _run_live(monkeypatch, [SELL_PHONE])

        with session_scope() as session:
            offer = session.scalar(select(Offer))
            assert offer is not None
            assert offer.verdict is Verdict.DUPLICATE
            assert offer.state is OfferState.SETTLED
            assert offer.error_code is None
            assert offer.settled_at is not None

    async def test_the_next_number_is_still_offered(
        self, selling_world, monkeypatch, tmp_path
    ) -> None:
        """The whole point. One number being spent with this buyer says nothing about the
        next one, and the batch must not stop — or stall — on it."""
        _second_sellable_account(tmp_path)
        selling_world.set_account(SECOND_PHONE, outcome=VerifyOutcome.ALIVE)
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
            SECOND_PHONE: [CODE_REQUEST],
        }

        outcome = await _run_live(monkeypatch, [SELL_PHONE, SECOND_PHONE])

        assert outcome.stop_reason == "completed"
        assert [o.phone for o in outcome.offers] == [SELL_PHONE, SECOND_PHONE]
        assert outcome.offers[0].verdict is Verdict.DUPLICATE
        sent = [text for _peer, text in selling_world.sent]
        assert f"+{SECOND_PHONE}" in sent, "the second number went over"
        assert LOGIN_CODE in sent, "and its own login code did too — this one is a real sale"


class TestItIsAboutThisNumber:
    """A closing answer is only closing if it is about the number in hand.

    These bots post per-account lines into the same chat unprompted and out of order, which is
    why `classify(expect_phone=…)`, `_handover_acknowledged` and
    `settlement._refuse_on_a_reply_about_someone_else` all exist. The three "already exists"
    wordings name nobody, so they are always about the offer in hand — but two of the kinds
    read beside them do name an account, and reading those without the guard lets one number's
    answer end another number's exchange.
    """

    async def test_a_refusal_about_another_account_does_not_end_this_one(
        self, selling_world, monkeypatch, tmp_path
    ) -> None:
        """TG GET's freeze names its number. Landing inside the *next* number's wait, it used
        to abandon that number's script before the buyer had answered it — spending its one
        offer to this buyer (**B6**) on a message about somebody else."""
        _second_sellable_account(tmp_path)
        selling_world.set_account(SECOND_PHONE, outcome=VerifyOutcome.ALIVE)
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SECOND_PHONE: [
                f"❄️ - The account +{SELL_PHONE} is frozen by the company.",
                CODE_REQUEST,
            ],
        }

        outcome = await _run_live(monkeypatch, [SECOND_PHONE])

        sent = [text for _peer, text in selling_world.sent]
        assert LOGIN_CODE in sent, (
            "the late refusal was about another number; this one's own code request stood"
        )
        assert outcome.offers[0].verdict is not Verdict.DUPLICATE

    async def test_an_acknowledgement_about_another_account_hands_nothing_over(
        self, selling_world, monkeypatch, tmp_path
    ) -> None:
        """The same guard, on the side that matters most: a `Send Code +<someone else>` must
        never be read as this number being asked for, because the answer to that is the login
        code itself (**B7/B8**)."""
        _second_sellable_account(tmp_path)
        selling_world.set_account(SECOND_PHONE, outcome=VerifyOutcome.ALIVE)
        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [f"[🇸🇷]-Send Code +{SECOND_PHONE}"],
        }

        await _run_live(monkeypatch, [SELL_PHONE])

        assert LOGIN_CODE not in [text for _peer, text in selling_world.sent]
        assert not [c for c in selling_world.calls if c[0] == "wait_for_login_code"]


class TestTheConsoleIsNotToldItWasHandedOver:
    async def test_the_offer_never_passes_through_a_handed_over_stage(
        self, selling_world, monkeypatch
    ) -> None:
        """`classifying` is what the script reaches after the number has been over and
        answered, and the run console reads it — with `code_sent` and `account_received` — as
        *"Held by buyer"*. Nothing was handed over here."""
        from app.server.domain.states import HANDED_OVER_STAGES

        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [TGLION_DUPLICATE],
        }

        seen: list[str] = []
        original = selling._stage_writer

        def spy(offer_id: int):
            write = original(offer_id)

            def wrapped(stage, transcript):
                seen.append(str(stage))
                write(stage, transcript)

            return wrapped

        monkeypatch.setattr(selling, "_stage_writer", spy)

        await _run_live(monkeypatch, [SELL_PHONE])

        claimed = [s for s in seen if s in {str(stage) for stage in HANDED_OVER_STAGES}]
        assert claimed == [], f"the console was told the buyer had it: {claimed}"
