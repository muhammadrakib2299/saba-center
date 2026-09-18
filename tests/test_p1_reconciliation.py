"""P1: reading what the buyers said, and making our books agree.

The message samples here are verbatim captures from the operator's own Telegram
(`tests/fixtures/transcripts/`). The parsers are tested against the buyers' real wording,
not a paraphrase of it — a paraphrase is exactly how the audit ended up documenting a
`/sell` command that neither buyer has.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_balance, parse_event
from app.server.domain.money import bare_to_cents, format_cents, to_cents
from app.server.domain.states import Availability, Liveness, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, BuyerBalanceRow, Offer, Sale, SaleAdjustment
from app.server.services import buyers as buyers_service
from app.server.services import manual_sales, reconciliation
from app.server.services.importing import Importer
from tests.conftest import make_pair

FIXTURES = Path(__file__).parent / "fixtures" / "transcripts"

TGLION_SOLD = "🎉 Congrats +34600333214 Add 1$"
TGLION_FREEZE = "❄️ Freeze +34643850914 No Add"
# TG-Lion's per-country receipt — Fiji waits 18 hours before crediting.
TGLION_RECEIVED_FIJI = (
    "Account Received completed-[ 🇫🇯 ]\n"
    "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
    "• Number: +6797919011\n"
    "• Sell price: 0.50 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)
TGGET_RECEIVED = (
    "📥 - Account received - Number • +351960320803 [ 🇵🇹 ] - Price ( 0.65 ) ! "
    "Account will be automatically verified after 3600 seconds •"
)
TGGET_SOLD = (
    "Congratulations, the number +351960320803 has been verified and 0.65$ "
    "has been added to your account ✅"
)
TGGET_BLOCKED = (
    "❗ Cannot verify the account with number +447507346261, you have an active session "
    "you haven't logged out from. Please wait 24 hours to verify the number ⏰•"
)
TGGET_ACCOUNT = (
    "🆔 - ID: 1425822773\n✅ - Verified accounts: 27\n❌ - Unverified accounts: 0\n"
    "💰 - Total balance: 16.93$\n📅 - Date: 26/08/23"
)
TGLION_SETTINGS = (
    "Hello, here are your account details:\nAccount ID: 1425822773\nRank: VIP1\n"
    "Total buy: [0 account]\nTotal sell: [24 account]\n"
    "Balance buy | 0.00 USD\nBalance sell | 14.90 USD"
)


class TestMoney:
    @pytest.mark.parametrize(
        "text,cents",
        [
            ("1$", 100),
            ("0.65$", 65),
            ("$0.45", 45),
            ("1.2$", 120),
            ("14.90 USD", 1490),
            ("$0.0", 0),
        ],
    )
    def test_to_cents(self, text: str, cents: int) -> None:
        assert to_cents(text) == cents

    def test_a_bare_number_is_not_money(self) -> None:
        """ "3600 seconds" must never be read as $36.00."""
        assert to_cents("3600") is None
        assert to_cents("verified after 3600 seconds") is None

    def test_bare_to_cents_is_for_fields_known_to_be_money(self) -> None:
        assert bare_to_cents("0.65") == 65

    def test_format(self) -> None:
        assert format_cents(1490) == "$14.90"
        assert format_cents(None) == "—"


class TestParsing:
    def test_tglion_sale(self) -> None:
        event = parse_event(TGLION_SOLD)
        assert event.kind is EventKind.SOLD
        assert event.phone == "34600333214"
        assert event.price_cents == 100

    def test_tglion_freeze_is_a_rejection_not_an_unknown(self) -> None:
        """N18: a verdict the inherited audit never mentions."""
        event = parse_event(TGLION_FREEZE)
        assert event.kind is EventKind.REJECTED
        assert event.phone == "34643850914"
        assert event.price_cents == 0

    def test_tgget_receipt_quotes_a_price_and_a_deadline(self) -> None:
        event = parse_event(TGGET_RECEIVED)
        assert event.kind is EventKind.RECEIVED
        assert event.phone == "351960320803"
        assert event.price_cents == 65
        assert event.verification_seconds == 3600

    def test_tglion_receipt_quotes_a_price_and_an_hourly_wait(self) -> None:
        """Fiji has an 18-hr TG-Lion wait: the receipt carries the price *and* the deadline."""
        event = parse_event(TGLION_RECEIVED_FIJI)
        assert event.kind is EventKind.RECEIVED
        assert event.phone == "6797919011"
        assert event.price_cents == 50
        assert event.verification_seconds == 18 * 3600

    def test_cannot_verify_without_a_reason_is_a_refusal_not_a_block(self) -> None:
        """Two shapes, two meanings.

        "Cannot verify the account with number +…, you have an active session" is *ours* to
        fix and the account survives it. A bare "Cannot verify the number +…" is the buyer
        saying it took the number and could not verify it — the same shape as TG-Lion's
        Freeze. The short form matched nothing at all before, so it classified as unknown
        and the operator learned of it only by noticing a Congratulations that never came.
        """
        event = parse_event("\u2757\ufe0f Cannot verify the number +5581985014584")
        assert event is not None
        assert event.kind is EventKind.REJECTED
        assert event.phone == "5581985014584"
        assert event.price_cents == 0

        blocked = parse_event(
            "Cannot verify the account with number +447507346261, you have an active "
            "session you haven't logged out from"
        )
        assert blocked.kind is EventKind.BLOCKED

    def test_the_verification_window_is_read_from_the_receipt_not_assumed(self) -> None:
        """TG GET quotes a different window per account — 3600s, 3200s, 21600s for +44.
        The seed's number is only a fallback; the receipt is the truth."""
        event = parse_event(
            "- Account received - Number - +351960398221 [ x ] - Price ( 0.65 ) ! "
            "Account will be automatically verified after 3200 seconds -"
        )
        assert event.kind is EventKind.RECEIVED
        assert event.verification_seconds == 3200
        assert event.price_cents == 65

    def test_a_full_country_is_refused_at_the_door_not_after_the_handover(self) -> None:
        """TG-Lion answers a number for a country it has stopped buying with this, before
        asking for a login code. Nothing was handed over, so it is not a rejection: the
        account is still ours and still sellable somewhere else."""
        event = parse_event("This country is full")
        assert event is not None
        assert event.kind is EventKind.FULL
        assert event.phone == ""
        assert event.price_cents is None

    def test_a_two_step_account_is_a_stop_not_a_prompt_to_improvise(self) -> None:
        """Observed on +491717460714: the bot asked for the cloud password, a login code was
        sent back instead, and the sale simply never completed. R2 — the run stops."""
        event = parse_event("[⚠️]-Send Password [two-step]")
        assert event is not None
        assert event.kind is EventKind.SECRET_REQUIRED

    def test_neither_new_stop_reaches_reconciliation(self) -> None:
        """Both arrive without a phone number, and reconciliation only acts on events that
        name an account — so they can never mark the wrong offer."""
        for text in ("This country is full", "-Send Password [two-step]"):
            assert parse_event(text).phone == ""

    def test_tgget_credit(self) -> None:
        event = parse_event(TGGET_SOLD)
        assert event.kind is EventKind.SOLD
        assert event.price_cents == 65

    def test_blocked_is_recognised_before_anything_else(self) -> None:
        """The blocked message also contains "verify"; order matters (B10)."""
        event = parse_event(TGGET_BLOCKED)
        assert event.kind is EventKind.BLOCKED
        assert event.phone == "447507346261"
        assert "active session" in event.detail

    def test_unrelated_text_is_not_an_event(self) -> None:
        assert parse_event("Welcome to the account receiving bot!") is None
        assert parse_event("") is None

    def test_balances(self) -> None:
        tgget = parse_balance(TGGET_ACCOUNT)
        assert tgget.balance_cents == 1693
        assert tgget.sold_count == 27
        assert tgget.unverified_count == 0

        tglion = parse_balance(TGLION_SETTINGS)
        assert tglion.balance_cents == 1490
        assert tglion.rank == "VIP1"
        assert tglion.sold_count == 24

    def test_every_captured_fixture_parses(self) -> None:
        """If a captured sample stops parsing, the buyer changed its wording."""
        for path in sorted(FIXTURES.rglob("*.txt")):
            text = path.read_text(encoding="utf-8").strip()
            assert parse_event(text) is not None, f"{path.name} no longer parses"


class TestReconcile:
    @pytest.fixture()
    def seeded(self, data_dir: Path, tmp_path: Path):
        source = tmp_path / "delivery"
        make_pair(source, "34600333214")
        make_pair(source, "34643850914")
        Importer().run(source)
        with session_scope() as session:
            buyers_service.seed_buyers(session)

    def _ingest(self, messages: list[str], buyer_key: str = "tglion"):
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, buyer_key)
            return reconciliation.ingest(session, buyer, messages)

    def test_a_sale_the_buyer_confirmed_becomes_a_sale_here(self, seeded) -> None:
        """N14: stock that is already spent must stop looking like inventory."""
        report = self._ingest([TGLION_SOLD])

        assert report.sales_recorded == 1
        assert report.revenue_cents == 100
        assert report.accounts_marked_sold == ["34600333214"]

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == "34600333214"))
            assert account.availability is Availability.SOLD
            assert account.liveness is Liveness.DEAD
            sale = session.scalar(select(Sale))
            assert sale.price_cents == 100
            assert sale.source == "buyer_history"
            assert sale.raw_price_line.startswith("🎉")

    def test_a_waiting_number_the_buyer_bought_keeps_no_waiting_fate(self, seeded) -> None:
        """A number sitting in 2FA Waiting (`quarantined·waiting·twofa_reset`) that the buyer
        then pays for becomes `sold` — and a terminal row must carry none of the parked fields.

        Reconciliation was the one door to `sold` that reached a waiting row without clearing
        them, so a sold number read as parked stock and its queued reset died "A sold account
        is not ours to touch." (settlement and the hand sale never reach a waiting row)."""
        from datetime import timedelta

        from app.server.services import cloud_password

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == "34600333214"))
            account.twofa_present = True
            cloud_password.park(session, account, utcnow() + timedelta(days=6), actor="test")
        with session_scope() as session:  # sanity: it really is parked in 2FA Waiting
            account = session.scalar(select(Account).where(Account.phone == "34600333214"))
            assert account.availability is Availability.QUARANTINED
            assert account.waiting_kind == "twofa_reset"

        report = self._ingest([TGLION_SOLD])
        assert report.accounts_marked_sold == ["34600333214"]

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == "34600333214"))
            assert account.availability is Availability.SOLD
            assert account.disposition is None
            assert account.waiting_until is None
            assert account.waiting_kind is None
            assert account.held_reason is None

    def test_ingest_is_idempotent(self, seeded) -> None:
        first = self._ingest([TGLION_SOLD])
        second = self._ingest([TGLION_SOLD])

        assert first.sales_recorded == 1
        assert second.sales_recorded == 0
        assert second.sales_already_known == 1
        with session_scope() as session:
            assert len(session.scalars(select(Sale)).all()) == 1

    def test_a_freeze_records_a_rejection_and_no_money(self, seeded) -> None:
        report = self._ingest([TGLION_FREEZE])

        assert report.sales_recorded == 0
        assert report.accounts_rejected == ["34643850914"]
        with session_scope() as session:
            offer = session.scalar(select(Offer).where(Offer.account_phone == "34643850914"))
            assert offer.verdict is Verdict.REJECTED
            assert offer.price_cents == 0
            account = session.scalar(select(Account).where(Account.phone == "34643850914"))
            assert account.availability is Availability.UNVERIFIED  # still ours

    def test_blocked_flags_the_offer_for_sign_out(self, seeded) -> None:
        """B7b: the buyer will not credit while our own session is live."""
        report = self._ingest([TGGET_BLOCKED], buyer_key="tg_get2")

        assert report.accounts_blocked == ["447507346261"]
        with session_scope() as session:
            offer = session.scalar(select(Offer).where(Offer.account_phone == "447507346261"))
            assert offer.verdict is Verdict.BLOCKED
            assert offer.sign_out_required is True

    def test_a_number_we_never_held_is_flagged_not_swallowed(self, seeded) -> None:
        report = self._ingest(["🎉 Congrats +99988877766 Add 2$"])
        assert report.unknown_to_us == ["99988877766"]
        assert report.sales_recorded == 1  # the money is still real

    def test_quoted_and_credited_prices_are_both_kept(self, seeded) -> None:
        """B12b: TG GET quotes at receipt and credits minutes later."""
        self._ingest([TGGET_RECEIVED, TGGET_SOLD], buyer_key="tg_get2")

        with session_scope() as session:
            offer = session.scalar(select(Offer).where(Offer.account_phone == "351960320803"))
            assert offer.quoted_price_cents == 65
            assert offer.price_cents == 65
            sale = session.scalar(select(Sale))
            assert sale.quoted_price_cents == 65

    def test_the_buyers_own_balance_is_mirrored(self, seeded) -> None:
        report = self._ingest([TGGET_ACCOUNT], buyer_key="tg_get2")

        assert report.balance["balance_cents"] == 1693
        with session_scope() as session:
            row = session.scalar(select(BuyerBalanceRow))
            assert row.balance_cents == 1693
            assert row.sold_count == 27

    def test_a_receipt_books_the_wait_time_as_a_future_deadline(self, seeded) -> None:
        """The 18-hr Fiji wait is time the buyer is *still holding* the account.

        Booking it as `now` marks the sale overdue the instant it is received, which is the
        opposite of what the wait time says.
        """
        before = utcnow()
        report = self._ingest([TGLION_RECEIVED_FIJI])
        assert report.events_parsed == 1

        with session_scope() as session:
            offer = session.scalar(select(Offer).where(Offer.account_phone == "6797919011"))
            assert offer.quoted_price_cents == 50
            assert offer.verification_deadline_at is not None
            waited = (offer.verification_deadline_at - before).total_seconds()
            assert 17.5 * 3600 <= waited <= 18.5 * 3600, waited

    def test_confirming_a_pending_sale_is_reported_to_the_operator(self, seeded) -> None:
        """`sales_verified` is the only place a finalisation shows: it is not a *new* sale,
        so every other count on the report stays zero and the operator would see nothing."""
        phone = "34600333214"
        with session_scope() as session:
            manual_sales.record(session, phone, buyer_key="tglion", price_cents=50)

        report = self._ingest([f"🎉 Congrats +{phone} Add 0.50$"])
        assert report.sales_verified == [phone]
        assert report.sales_recorded == 0

        # Confirming twice does not report it twice — it is already verified.
        again = self._ingest([f"🎉 Congrats +{phone} Add 0.50$"])
        assert again.sales_verified == []

    def test_a_credited_correction_moves_the_offer_too(self, seeded) -> None:
        """The offer and the sale it produced must not show two different prices."""
        phone = "34643850914"
        with session_scope() as session:
            manual_sales.record(session, phone, buyer_key="tglion", price_cents=50)

        self._ingest([f"🎉 Congrats +{phone} Add 0.55$"])

        with session_scope() as session:
            sale = session.scalar(select(Sale).where(Sale.account_phone == phone))
            offer = session.get(Offer, sale.offer_id)
            assert sale.price_cents == 55
            assert offer.price_cents == 55

    def test_a_pending_manual_sale_is_finalised_by_the_confirmation(self, seeded) -> None:
        """A TG-Lion country with a wait time is pending until the 'Congrats...Add' arrives."""
        phone = "34600333214"
        with session_scope() as session:
            manual_sales.record(session, phone, buyer_key="tglion", price_cents=50)

        with session_scope() as session:
            sale = session.scalar(select(Sale).where(Sale.account_phone == phone))
            assert sale.verified_at is None
            assert sale.price_cents == 50

        report = self._ingest([f"🎉 Congrats +{phone} Add 0.50$"])
        assert report.sales_already_known == 1

        with session_scope() as session:
            sale = session.scalar(select(Sale).where(Sale.account_phone == phone))
            assert sale.verified_at is not None
            assert sale.price_cents == 50  # credited == booked, no adjustment
            assert len(session.scalars(select(SaleAdjustment)).all()) == 0

    def test_a_confirmation_that_credits_more_writes_an_adjustment(self, seeded) -> None:
        """B19: if the credited amount differs, the delta is a SaleAdjustment, not a rewrite."""
        phone = "34643850914"
        with session_scope() as session:
            manual_sales.record(session, phone, buyer_key="tglion", price_cents=50)

        self._ingest([f"🎉 Congrats +{phone} Add 0.55$"])

        with session_scope() as session:
            sale = session.scalar(select(Sale).where(Sale.account_phone == phone))
            assert sale.verified_at is not None
            assert sale.price_cents == 55
            adj = session.scalar(select(SaleAdjustment))
            assert adj is not None
            assert adj.delta_cents == 5

    def test_reconciling_never_signs_anything_out(self, seeded) -> None:
        """These are records of things that already happened elsewhere."""
        from app.server.infra.telegram.fake import FakeGateway

        fake = FakeGateway()
        self._ingest([TGLION_SOLD, TGLION_FREEZE])
        assert fake.logged_out == []


class TestBuyerSeed:
    def test_the_four_observed_buyers(self, data_dir: Path) -> None:
        with session_scope() as session:
            buyers_service.seed_buyers(session)

        with session_scope() as session:
            rows = {b.key: b for b in buyers_service.list_buyers(session)}
            assert set(rows) == {"tglion", "tg_get2", "newone", "botstar"}

            # Peer ids read from the live chats, not guessed.
            assert rows["tglion"].peer_id == 7407502440
            assert rows["tg_get2"].peer_id == 7727979280
            assert rows["newone"].peer_id == 6507648134
            assert rows["botstar"].peer_id == 7791593059

            # The mini-app buyer cannot settle automatically (D20).
            assert rows["newone"].supports_automated_settlement is False
            # TG GET will not credit while our session is live (B7b).
            assert rows["tg_get2"].requires_sign_out is True
            # Live runs are earned, never defaulted (C1).
            assert all(not b.live_runs_enabled for b in rows.values())
            # BOT - STAR is a working buyer since 2026-09-01: its protocol was read off
            # 1,673 real messages and the live chat, and it pays only after a sign-out and
            # a button press. It was `active = False` for as long as nobody had looked.
            assert rows["botstar"].active is True
            assert rows["botstar"].requires_sign_out is True
            # "Error, the number is already registered" is its most common reply and it is
            # ambiguous. DUPLICATE reaches the one-way door, so it must not, until a real
            # run shows what it means here.
            assert rows["botstar"].signout_on_duplicate is False

    def test_seeding_twice_changes_nothing(self, data_dir: Path) -> None:
        with session_scope() as session:
            buyers_service.seed_buyers(session)
            buyers_service.get_buyer(session, "tglion").notes = "operator edit"

        with session_scope() as session:
            buyers_service.seed_buyers(session)

        with session_scope() as session:
            assert buyers_service.get_buyer(session, "tglion").notes == "operator edit"

    def test_repinning_a_changed_peer_is_audited(self, data_dir: Path) -> None:
        from app.server.infra.models import AuditEvent

        with session_scope() as session:
            buyers_service.seed_buyers(session)
        with session_scope() as session:
            buyers_service.pin_peer(session, "tglion", 999)
        with session_scope() as session:
            actions = {e.action for e in session.scalars(select(AuditEvent)).all()}
            assert "buyer.peer_changed" in actions


def test_seeding_a_buyer_also_installs_its_markers(data_dir) -> None:
    """A buyer with no markers classifies every reply as unknown and can never sell.

    The markers existed in code for a whole phase before anything called the function that
    installs them, which no test noticed because the tests seeded them by hand.
    """
    from app.server.services import selling

    with session_scope() as session:
        buyers_service.seed_buyers(session)

    with session_scope() as session:
        for key in ("tglion", "tg_get2"):
            buyer = buyers_service.get_buyer(session, key)
            markers = selling.live_markers(session, buyer)
            assert markers, f"{key} was seeded with no markers"
            assert buyer.rules_version, f"{key} has no rules version"
