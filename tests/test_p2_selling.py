"""P2: the selling engine, running against a scripted Telegram.

The most important assertions in this file are the negative ones. A dry run must produce a
full transcript and a real verdict and still leave every account exactly where it was —
and even a `sold` verdict must not reach the door, because the door is P3.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.classifier import Marker, classify, danger_report, rules_version
from app.server.domain.states import Availability, Liveness, OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    CountryCapacity,
    Offer,
    SellerAccount,
    Transcript,
)
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from app.server.services.importing import Importer
from tests.conftest import TGLION_PEER, make_pair
from tests.conftest import script as _script

SOLD = "🎉 Congrats +34600333214 Add 1$"
FREEZE = "❄️ Freeze +34600333214 No Add"
RECEIVED = (
    "📥 - Account received - Number • +34600333214 [ 🇪🇸 ] - Price ( 0.75 ) ! "
    "Account will be automatically verified after 3600 seconds •"
)
CREDITED = (
    "Congratulations, the number +34600333214 has been verified and 0.75$ "
    "has been added to your account ✅"
)
BLOCKED = (
    "❗ Cannot verify the account with number +34600333214, you have an active session "
    "you haven't logged out from. Please wait 24 hours to verify the number ⏰•"
)

PHONE = "34600333214"


class TestClassifier:
    def markers(self) -> list[Marker]:
        return [
            Marker(1, "rejected", r"\bfreeze\b.*\bno\s*add\b", True),
            Marker(2, "sold", r"\bcongrats\b.*\badd\b", True),
            Marker(3, "blocked", "active session you haven't logged out"),
            Marker(4, "duplicate", "already"),
            Marker(5, "failed", "already failed to add"),
        ]

    def test_a_sale_is_recognised_with_its_price(self) -> None:
        result = classify(SOLD, self.markers())
        assert result.verdict is Verdict.SOLD
        assert result.price_cents == 100
        assert result.matched_marker_id == 2

    def test_freeze_is_a_rejection_and_pays_nothing(self) -> None:
        result = classify(FREEZE, self.markers())
        assert result.verdict is Verdict.REJECTED
        assert result.is_destructive is False

    def test_duplicate_is_tested_before_failed(self) -> None:
        """B10 — the single most valuable paragraph inherited from the audit.

        A duplicate line also contains failure words. Testing failures first swallows the
        whole duplicate category, and those accounts are never signed out.
        """
        text = "This number was already failed to add — already in our system."
        assert classify(text, self.markers()).verdict is Verdict.DUPLICATE

    def test_an_unmatched_reply_is_unknown_and_harmless(self) -> None:
        result = classify("something entirely new from the bot", self.markers())
        assert result.verdict is Verdict.UNKNOWN
        assert result.is_destructive is False
        assert result.matched_marker_id is None

    def test_an_empty_reply_is_unknown(self) -> None:
        assert classify("", self.markers()).verdict is Verdict.UNKNOWN

    def test_no_markers_means_nothing_is_ever_destructive(self) -> None:
        """The strongest property in the system: without a marker, nothing is a sale."""
        for text in (SOLD, FREEZE, CREDITED, BLOCKED, RECEIVED):
            assert classify(text, []).verdict is Verdict.UNKNOWN

    def test_a_broken_regex_matches_nothing_rather_than_crashing(self) -> None:
        broken = [Marker(9, "sold", "((((", True)]
        assert classify(SOLD, broken).verdict is Verdict.UNKNOWN

    def test_rules_version_changes_when_a_marker_does(self) -> None:
        before = rules_version(self.markers())
        after = rules_version([*self.markers(), Marker(6, "sold", "paid")])
        assert before != after
        assert rules_version(self.markers()) == before  # stable

    def test_the_danger_report_counts_newly_destructive_reclassifications(self) -> None:
        current = [Marker(1, "rejected", "freeze")]
        proposed = [*current, Marker(2, "sold", "congrats")]
        report = danger_report(
            [(1, SOLD, None), (2, FREEZE, None), (3, "hello", None)], current, proposed
        )
        assert report.newly_destructive == 1
        assert report.is_dangerous
        assert report.changed[0]["after"] == "sold"


class TestHandoverAcknowledgement:
    """What decides that a sign-out is owed.

    An automated run had never signed out of anything: `settle()` only accepts a `sold` or
    `duplicate` verdict, and neither buyer's receipt matches a marker. TG GET then answers
    "you have an active session you haven't logged out from" and never pays. The receipt —
    the buyer naming our number back to us — is the fact that opens the door.
    """

    RECEIPT = (
        "Account Received completed-[ x ]"
        + chr(10)
        + "- Number: +{phone}"
        + chr(10)
        + "- Sell price: 0.20 USD"
        + chr(10)
        + "- Country wait time: 18 hrs"
    )

    def _transcript(self, text: str) -> list[dict]:
        return [
            {"direction": "out", "text": "/sell", "at": ""},
            {"direction": "in", "text": "Send phone number", "at": ""},
            {"direction": "out", "text": PHONE, "at": ""},
            {"direction": "in", "text": text, "at": ""},
        ]

    def test_the_buyers_own_receipt_is_the_acknowledgement(self) -> None:
        found = selling._handover_acknowledged(
            self._transcript(self.RECEIPT.format(phone=PHONE)), PHONE
        )
        assert found is not None
        assert found.price_cents == 20
        assert found.verification_seconds == 18 * 3600

    def test_a_receipt_for_a_different_number_is_not_an_acknowledgement(self) -> None:
        """Both bots confirm unprompted, so an unrelated account's message can land in the
        middle of ours. Reading it as our receipt would sign out the wrong credential."""
        assert (
            selling._handover_acknowledged(
                self._transcript(self.RECEIPT.format(phone="99988877766")), PHONE
            )
            is None
        )

    def test_our_own_outgoing_number_is_not_an_acknowledgement(self) -> None:
        """Only what the *buyer* said counts. We send the number; that is not receipt."""
        transcript = [{"direction": "out", "text": self.RECEIPT.format(phone=PHONE), "at": ""}]
        assert selling._handover_acknowledged(transcript, PHONE) is None

    def test_a_reply_with_no_receipt_acknowledges_nothing(self) -> None:
        assert (
            selling._handover_acknowledged(self._transcript("This country is full"), PHONE) is None
        )
        assert selling._handover_acknowledged([], PHONE) is None

    async def test_a_dry_run_records_the_receipt_but_never_settles(self, selling_world) -> None:
        _script(selling_world, self.RECEIPT.format(phone=PHONE))

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert outcome.offers[0].handover_ack is False, "a dry run destroys nothing"
        assert selling_world.logged_out == []
        with session_scope() as session:
            account = inventory.get_account(session, PHONE)
            assert account.availability is Availability.SELLABLE


class TestSellerWiring:
    """The bug a real dry run caught: the run opened a hardcoded, unauthorised session
    instead of the connected account, and died on the first Telegram call. A run must use
    the connected account's own session, and refuse cleanly when there is none."""

    async def test_a_run_uses_the_connected_seller_session(self, selling_world) -> None:
        from app.server.services.sellers import seller_session_path

        captured: dict[str, object] = {}
        original = selling_world.seller_session

        async def spy(phone, session_path):
            captured["phone"] = phone
            captured["path"] = session_path
            return await original(phone, session_path)

        selling_world.seller_session = spy  # type: ignore[method-assign]
        _script(selling_world, SOLD)
        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert captured["phone"] == "10000000000"
        assert captured["path"] == seller_session_path("10000000000")

    async def test_a_run_without_a_connected_account_is_refused_cleanly(
        self, selling_world
    ) -> None:
        from app.server.domain.errors import ConflictError

        with session_scope() as session:
            for seller in session.scalars(select(SellerAccount)):
                seller.authorized = False

        with pytest.raises(ConflictError) as refused:
            await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        assert refused.value.code == "run.no_seller"


class TestDryRun:
    async def test_a_dry_run_produces_a_verdict_and_a_transcript(self, selling_world) -> None:
        _script(selling_world, SOLD)

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert outcome.offers[0].verdict is Verdict.SOLD
        assert outcome.offers[0].price_cents == 100
        with session_scope() as session:
            transcript = session.scalar(select(Transcript))
            assert transcript is not None
            assert any(m["direction"] == "in" for m in transcript.messages)

    async def test_a_dry_run_never_signs_anything_out(self, selling_world) -> None:
        """I3 — even a confirmed sale stops at the door in P2."""
        _script(selling_world, SOLD)
        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        assert selling_world.logged_out == []

    async def test_a_sale_leaves_the_account_sellable_until_settlement_exists(
        self, selling_world
    ) -> None:
        _script(selling_world, SOLD)
        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is Availability.SELLABLE
            offer = session.scalar(select(Offer))
            assert offer.verdict is Verdict.SOLD
            assert offer.state is OfferState.NEEDS_ATTENTION  # waiting for P3
            assert offer.signed_out is False

    async def test_an_unknown_reply_changes_nothing(self, selling_world) -> None:
        _script(selling_world, "a brand new sentence nobody has taught us")

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        # A dry run never sends the number, so no receipt can come and no marker can
        # match. That is a finished rehearsal, not an unclassifiable reply (§76).
        assert outcome.offers[0].verdict is Verdict.REHEARSED
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is Availability.SELLABLE
            assert account.liveness is Liveness.ALIVE

    async def test_the_rules_version_is_stamped_on_every_offer(self, selling_world) -> None:
        _script(selling_world, SOLD)
        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        with session_scope() as session:
            offer = session.scalar(select(Offer))
            assert offer.rules_version
            assert offer.matched_marker_id is not None

    async def test_messages_go_to_the_pinned_peer(self, selling_world) -> None:
        """B13 — never to a handle."""
        _script(selling_world, SOLD)
        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        assert all(peer_id == TGLION_PEER for peer_id, _ in selling_world.sent)


class TestPreflight:
    async def test_one_number_one_offer(self, selling_world, monkeypatch) -> None:
        """B6 — and the second attempt must cost nothing at all.

        Stated over *real* offers. A dry run no longer counts as one, because a dry run no
        longer hands the account over: it stops before the number and the login code, so
        the buyer has not seen the account and nothing has been spent.
        """
        from app.server import config

        monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
        config.reset_settings_cache()

        _script(selling_world, "unrecognised")
        with session_scope() as session:
            buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
            token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=[PHONE])
        await selling.run_offers(
            buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=token
        )
        after_first = len(selling_world.sent)

        second = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        # Filtered out before the loop (§96): no offer row, no message, and the run says why.
        assert second.offers == []
        assert len(selling_world.sent) == after_first  # not one further message

    async def test_a_dry_run_never_hands_the_account_over(self, selling_world) -> None:
        """The rehearsal must not be the thing that loses the account.

        A dry run used to send the number and then the login code — the interpreter did not
        know the run was dry, only settlement did. Following the documented ritual therefore
        handed a working credential to the buyer.
        """
        _script(selling_world, "unrecognised")

        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        sent = [text for _peer, text in selling_world.sent]
        assert PHONE not in sent, "the number must not reach the buyer in a dry run"
        assert "12345" not in sent, "nor the login code"
        assert sent == ["/sell"], "only the entry command is rehearsed"

    async def test_an_unverified_account_is_not_offered(self, selling_world, tmp_path) -> None:
        source = tmp_path / "more"
        make_pair(source, "963992400915")
        Importer().run(source)

        outcome = await selling.run_offers(
            buyer_key="tglion", phones=["963992400915"], dry_run=True
        )

        assert outcome.offers[0].verdict is Verdict.FAILED
        assert "never verified" in outcome.offers[0].detail
        assert selling_world.sent == []

    async def test_a_full_country_is_skipped_without_a_message(self, selling_world) -> None:
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, "tglion")
            # `last_full_at` is the buyer's own fact and is stated: since the operator's close
            # got columns of its own, a row with none of the buyer's columns set is a row that
            # exists only for a close, and it no longer carries a date by default.
            session.add(
                CountryCapacity(
                    buyer_id=buyer.id, country_iso="es", last_full_at=utcnow(), note="full"
                )
            )

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        # Known full before the run starts, so it is filtered out before the loop (§96): no
        # offer row, no message, and the run names the reason.
        assert outcome.offers == []
        assert selling_world.sent == []
        from app.server.infra.models import SellRun

        with session_scope() as session:
            run = session.scalar(select(SellRun))
            assert run.params["skipped"] == [
                {"phone": PHONE, "reason": "TG-LioN | API is full for ES", "kind": "country_full"}
            ]

    async def test_a_2fa_gap_is_caught_before_a_message_is_spent(
        self, selling_world, tmp_path
    ) -> None:
        """R2 — the recurring failure the predecessor discovered mid-conversation.

        Since **D84** the stop comes one step earlier than pre-flight: `eligible` names the
        row in the Sell dialog before the run starts, so no offer row is spent on it at all —
        and it no longer depends on `buyer.requires_2fa_password`, a flag no seed ever set.
        `preflight` keeps the same refusal for a row that somehow reaches it.
        """
        source = tmp_path / "locked"
        make_pair(source, "963992400915", twoFA="")
        Importer().run(source)
        with session_scope() as session:
            account = inventory.get_account(session, "963992400915")
            account.twofa_present = True
            account.twofa_password_enc = None
            inventory.record_verification(
                session,
                account,
                liveness=Liveness.ALIVE,
                availability=Availability.SELLABLE,
                result="alive",
            )

        outcome = await selling.run_offers(
            buyer_key="tglion", phones=["963992400915"], dry_run=True
        )

        assert outcome.offers == [], "skipped before an offer row is spent on it"
        assert selling_world.sent == []
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, "tglion")
            assert buyer.requires_2fa_password is False, "no flag needed"
            account = inventory.get_account(session, "963992400915")
            assert selling.preflight(session, account, buyer).verdict is Verdict.NEEDS_2FA
            _taken, skipped = selling.eligible(session, buyer, ["963992400915"])
        assert [reason.kind for _phone, reason in skipped] == ["twofa_gap"]


class TestRunSafety:
    async def test_a_live_run_needs_the_buyer_enabled(self, selling_world) -> None:
        """C1 — safety enforced by the server, not by a config default."""
        from app.server.domain.errors import ConflictError

        # The message names the switch, not just the ritual: reading a transcript sets
        # `reviewed_at` on an offer and never touches `live_runs_enabled`, so telling the
        # operator to "read the transcripts" was describing a step that does not unblock.
        with pytest.raises(ConflictError, match="Live runs are off"):
            await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=False)

    async def test_a_buyer_set_to_settle_by_hand_refuses_a_live_run(self, selling_world) -> None:
        """Live runs on is not enough: a run answers to *both* of D53's switches.

        This began as D20 — an undocumented API next to a `log_out` is the combination to
        avoid — and matched on the word "mini-app", because for a while the transport and the
        refusal were the same fact. They are not any more: §272 built the mini-app sell flow,
        and §275 made the flag an operator's switch with a handle on the Buyers page. So the
        refusal names *the switch*, and this test matches on that; a buyer of any transport
        set to settle by hand is refused here, which is the rule that actually holds.
        """
        from app.server.domain.errors import ConflictError

        with session_scope() as session:
            buyers_service.set_live_runs(session, "newone", True)

        with pytest.raises(ConflictError, match="settle by hand"):
            await selling.run_offers(buyer_key="newone", phones=[PHONE], dry_run=False)

    async def test_a_buyer_without_a_pinned_peer_cannot_run(self, selling_world) -> None:
        from app.server.domain.errors import ConflictError

        with session_scope() as session:
            session.scalar(select(Buyer).where(Buyer.key == "tglion")).peer_id = None

        with pytest.raises(ConflictError, match="pinned peer"):
            await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

    async def test_country_full_stops_the_run_and_records_the_capacity(
        self, selling_world, tmp_path
    ) -> None:
        source = tmp_path / "two"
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
            buyer = buyers_service.get_buyer(session, "tglion")
            from app.server.infra.models import BuyerMarker

            session.add(
                BuyerMarker(buyer_id=buyer.id, kind="country_full", pattern="country is full")
            )

        _script(selling_world, "Error, phone number capacity for this country is full!")
        outcome = await selling.run_offers(
            buyer_key="tglion", phones=[PHONE, "963992400915"], dry_run=True
        )

        # A full country is recorded and *skipped*, not fatal (§96): the Spanish number's
        # verdict closes Spain for this buyer, and the Syrian number is still offered — the
        # bot's reply here is the same for every send, so it reads full too, and that closes
        # Syria as well. What must not happen is the batch stopping at the first.
        assert outcome.stop_reason == "completed"
        assert [o.verdict for o in outcome.offers] == [Verdict.COUNTRY_FULL, Verdict.COUNTRY_FULL]
        with session_scope() as session:
            closed = {row.country_iso for row in session.scalars(select(CountryCapacity))}
            assert closed == {"es", "sy"}


class TestDialogueInterpreter:
    async def test_the_interpreter_has_no_sign_out_verb(self) -> None:
        """B25 — a mistaken or malicious dialogue cannot destroy anything."""
        assert "log_out" not in selling.DialogueInterpreter.VERBS
        assert "sign_out" not in selling.DialogueInterpreter.VERBS
        assert not any(
            "out" in v and v != "sign_out_required" for v in selling.DialogueInterpreter.VERBS
        )

    async def test_an_unknown_step_stops_the_dialogue_rather_than_improvising(
        self, selling_world
    ) -> None:
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, "tglion")
            buyer.dialogue = [{"step": "teleport"}, {"step": "send", "text": "/sell"}]

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        # A dry run never sends the number, so no receipt can come and no marker can
        # match. That is a finished rehearsal, not an unclassifiable reply (§76).
        assert outcome.offers[0].verdict is Verdict.REHEARSED
        assert selling_world.sent == []

    async def test_a_buyer_that_needs_sign_out_flags_the_offer(self, selling_world) -> None:
        """B7b — captured from TG GET, and it is why settlement is part of the protocol."""
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, "tglion")
            buyer.dialogue = [
                {"step": "submit_account"},
                {"step": "sign_out_required"},
                {"step": "await_final", "timeout_s": 5},
                {"step": "classify"},
            ]

        _script(selling_world, SOLD)
        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert outcome.offers[0].sign_out_required is True
        with session_scope() as session:
            assert session.scalar(select(Offer)).sign_out_required is True

    async def test_press_clicks_the_inline_button_when_the_bot_keeps_one(
        self, selling_world
    ) -> None:
        """`press` must *click* a real inline button, not type its label — typing does
        not fire the callback.

        The dialogue is set here rather than taken from the seed: §24 observed TG-Lion's
        real flow and there is no *Sell Account* button in it, so the seed no longer carries
        a `press` step. The verb remains supported for a buyer that does use one.
        """
        from app.server.infra.telegram import Message

        with session_scope() as session:
            buyers_service.get_buyer(session, "tglion").dialogue = [
                {"step": "press", "button": "Sell Account"},
                {"step": "submit_account"},
                {"step": "await_final", "timeout_s": 5},
                {"step": "classify"},
            ]

        chat = selling_world.chat(TGLION_PEER)
        chat.history.append(
            Message(
                id=99,
                peer_id=TGLION_PEER,
                text="Welcome",
                at="",
                buttons=("Sell Account",),
            )
        )
        selling_world.button_responses[(TGLION_PEER, "Sell Account")] = ["Send the account number"]
        _script(selling_world, SOLD)

        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert any(
            peer == TGLION_PEER and msg == 99 and label == "Sell Account"
            for (peer, msg, label) in selling_world.clicked
        ), f"the Sell Account button was not pressed: {selling_world.clicked}"
        assert (TGLION_PEER, "Sell Account") not in selling_world.sent  # not typed as text
        # No verdict is asserted: this is a dry run, so the account was never submitted and
        # the buyer never said anything about a sale. That is the point of a dry run — the
        # press is rehearsed, the account stays ours.
        # A dry run never sends the number, so no receipt can come and no marker can
        # match. That is a finished rehearsal, not an unclassifiable reply (§76).
        assert outcome.offers[0].verdict is Verdict.REHEARSED
        assert PHONE not in [text for _peer, text in selling_world.sent]

    async def test_press_falls_back_to_text_when_there_is_no_inline_button(
        self, selling_world
    ) -> None:
        """A reply keyboard — for which there is no `click` — is still triggered by
        sending its label as text. Nothing is clicked when no matching button exists."""
        with session_scope() as session:
            buyers_service.get_buyer(session, "tglion").dialogue = [
                {"step": "press", "button": "Sell Account"},
                {"step": "submit_account"},
                {"step": "await_final", "timeout_s": 5},
                {"step": "classify"},
            ]

        _script(selling_world, SOLD)

        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        assert selling_world.clicked == []
        assert (TGLION_PEER, "Sell Account") in selling_world.sent  # sent as text
        assert PHONE not in [text for _peer, text in selling_world.sent]  # still dry


# ------------------------------------------- the seeded dialogues, against what was observed


def test_the_seeded_dialogues_match_the_observed_workflows(data_dir) -> None:
    """Both bots were driven by hand on 2026-08-25, TG-Lion through its own command menu.

    TG GET:  +963992400915 -> "The code sent to number +963992400915"
    TG-Lion: /sell -> "Send phone number" -> +18733740378 -> 84316
             -> "Account Received completed-[US] ... Sell price: 0.20 USD ... 18 hrs"

    Both take the bare number as text and then wait for the login code. TG-Lion opens with
    `/sell`, which its menu lists and an earlier note claimed did not exist. Neither shows a
    *Sell Account* button in the flow — pressing that one is how a price refresh ended up in
    the sell dialogue instead.
    """
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        buyers_service.seed_buyers(session)

    with session_scope() as session:
        by_key = {b.key: b for b in session.scalars(select(Buyer))}

        tglion = [s["step"] for s in by_key["tglion"].dialogue]
        assert "press" not in tglion, "TG-Lion's real flow has no button in it"
        assert tglion.index("submit_account") < tglion.index("read_otp"), "number, then code"
        assert by_key["tglion"].dialogue[0] == {"step": "send", "text": "/sell"}
        # The `await` between submitting and reading is the fix from §77: TG-Lion answers
        # the number with "[..]-Send Code +<number>" and only *then* starts the sign-in that
        # makes Telegram send a code. Reading straight after the submit hunted for a code
        # nobody had caused yet, and the first live run failed on exactly that.
        assert tglion.index("submit_account") < tglion.index("read_otp"), "number, then code"
        assert tglion == [
            "send",
            "await",
            "submit_account",
            "await",
            "read_otp",
            "await",
            "capture",
            "capture",
            "await_final",
            "classify",
        ]

        tgget = [s["step"] for s in by_key["tg_get2"].dialogue]
        assert "read_otp" in tgget, "TG GET asks for the code before it quotes anything"
        assert tgget.index("submit_account") < tgget.index("read_otp") < tgget.index("capture")

        # `/start` is TG-Lion's *account menu*. The payout list is `/list`, then Sell.
        assert by_key["tglion"].commands["prices"] == "/list"
        assert by_key["tglion"].commands["sell"] == "/sell"
        assert by_key["tg_get2"].commands["prices"] == "/cap"

    with session_scope() as session:
        tglion = {b.key: b for b in session.scalars(select(Buyer))}["tglion"]
        # "Country wait time: 18 hrs", and the Congrats line lands about that much later.
        # Null here meant every TG-Lion sale had no deadline it could be late against.
        assert tglion.verification_seconds == 18 * 3600


def test_every_seeded_dialogue_step_is_a_verb_the_interpreter_knows(data_dir) -> None:
    """A typo in a seed would otherwise stop a run silently at 'unknown dialogue step'."""
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        buyers_service.seed_buyers(session)

    with session_scope() as session:
        for buyer in session.scalars(select(Buyer)):
            for step in buyer.dialogue or []:
                assert step["step"] in selling.DialogueInterpreter.VERBS, (
                    f"{buyer.key} uses unknown step {step['step']!r}"
                )
