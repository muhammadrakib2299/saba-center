"""A hand sale booked to the wrong buyer, and the right buyer's own chat proving it.

**What the operator found**, 2026-09-10. They sold `+584244951134` by hand, and in the drawer's
buyer list they picked **NewOne** by mistake. It went to **TG-LioN**, whose chat holds all three
messages of the hand-over — the number going out at 06:42:16, `[🇻🇪]-Send Code +584244951134`
coming back a second later, and the receipt at 06:42:36 naming 0.90 USD and an 18-hour wait.

Two things then went wrong, and they have one cause.

**The books could not be corrected.** Every lookup in `reconciliation._apply` is scoped to the
buyer *our row names* — `_find_sale(buyer.id, phone)`, `_find_offer(buyer.id, phone)` — so
TG-LioN's own receipt could not reach a sale filed under NewOne. Reconciliation did what it does
for a number it has never seen: it wrote a **second** offer, for the same phone, at the same
minute, with no sale attached. The books ended up holding one sale naming a buyer with no record
of the number, and one offer naming the buyer that has all of it.

**And the sale was invisible.** `manual_sales.record` never set `offer.seller_account_id`, so a
hand sale is traceable to no account — and the Sales page follows the connected account
(`seller = account || "here"`), where `earned_here` deliberately excludes exactly that. The
operator went to `/sales` to look for the number they had just sold and it was not there under
any option the page offers, *All Accounts* included.

**What is decided here and what is not.** A sale only moves when the buyer named on it has
**never mentioned the number** in its own chat, when it was **recorded by hand** (an automated
run offers to the buyer it ran against — that buyer cannot be a typo), and when it is still
**open**: no credit read, no refusal. The price the operator typed is left alone — B19, and the
credit corrects it through `SaleAdjustment` the way every other price disagreement is corrected.
What moves with the sale is the **quote**, because a quote is a claim about what *this buyer*
advertises, and the one on the row belonged to a buyer that was never party to the sale.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    BuyerCountryPrice,
    Offer,
    Sale,
    SaleAdjustment,
    SellerAccount,
)
from app.server.services import manual_sales, reconciliation
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import make_pair

#: The operator's own number and the two buyers from their own screen.
PHONE = "584244951134"
RIGHT = "tglion"
"""The buyer that actually received it — and whose chat says so."""
WRONG = "newone"
"""The buyer the operator picked in the drawer by mistake."""

#: The connected Telegram the hand-over went through, as it is named on `/profile`.
MINE = "8801611345818"

#: TG-LioN's own three messages, copied from the operator's record.
HANDED_OVER = f"+{PHONE}"
CODE_ASKED = f"[🇻🇪]-Send Code +{PHONE}"
RECEIPT = (
    "Account Received completed-[ 🇻🇪 ]\n"
    "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
    f"• Number: +{PHONE}\n"
    "• Sell price: 0.90 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)
CREDITED = (
    f"🎉 Congratulations, the number +{PHONE} has been verified and 0.90$ has been added "
    "to your account ✅"
)


def _seller(session) -> SellerAccount:
    row = SellerAccount(
        phone=MINE, authorized=True, active=True, is_default=True, label="Md. Rakib"
    )
    session.add(row)
    session.flush()
    return row


def _sellable(session) -> Account:
    account = session.scalar(select(Account).where(Account.phone == PHONE))
    account.availability = Availability.SELLABLE
    return account


@pytest.fixture()
def sold_to_the_wrong_buyer(data_dir: Path, tmp_path: Path) -> int:
    """One hand sale, booked to NewOne at the $1.20 NewOne advertises. Returns the sale id."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        _seller(session)
        _sellable(session)
        # NewOne's own Venezuela rate, which is where the $1.20 on the operator's row came
        # from: `manual_sales.record` reads the buyer's price list for the quote.
        session.add(
            BuyerCountryPrice(
                buyer_id=get_buyer(session, WRONG).id, country_iso="ve", price_cents=120
            )
        )
        result = manual_sales.record(
            session, PHONE, buyer_key=WRONG, price_cents=120, sign_out=False
        )
    return result["sale_id"]


def _on_record(buyer_key: str, text: str, *, at: object = None) -> None:
    """Put one message into a buyer's own chat, the way a history sync stores it.

    `ingest` applies messages; it does not keep them. The record — `buyer_messages`, with
    `event_phone` stamped by the same `_annotate` the store path uses — is what says whether a
    buyer has ever mentioned a number, so a test about that fact has to write one.
    """
    from app.server.infra.models import BuyerMessage
    from app.server.services.buyer_history import _annotate

    with session_scope() as session:
        buyer = get_buyer(session, buyer_key)
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == MINE))
        kind, phone, cents = _annotate(text, ())
        session.add(
            BuyerMessage(
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                peer_id=buyer.id,
                message_id=session.scalar(select(func.count(BuyerMessage.id))) + 1,
                sent_at=at or utcnow(),
                outgoing=False,
                text=text,
                event_kind=kind,
                event_phone=phone,
                price_cents=cents,
            )
        )


def _read(*messages: str, buyer_key: str = RIGHT, at: object = None):
    """Read one buyer's chat, through the connected account, the way a sync pass does."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == MINE))
        return reconciliation.ingest(
            session,
            get_buyer(session, buyer_key),
            [(text, at) for text in messages],
            seller_account_id=seller.id if seller else None,
        )


# --------------------------------------------------------- the sale names its account


def test_a_hand_sale_names_the_account_it_went_through(sold_to_the_wrong_buyer: int) -> None:
    """The half of this the operator saw first: the number was not on `/sales` at all.

    Nothing about the wrong buyer is involved. A hand sale goes out through the Telegram this
    app is signed in as — it is the account `hand_sale_watch` reads the buyer's reply on, and
    the account a sign-out would run on — and the offer never said so.
    """
    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        offer = session.get(Offer, sale.offer_id)
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == MINE))
        assert offer.seller_account_id == seller.id


def test_the_sales_page_can_find_a_hand_sale(sold_to_the_wrong_buyer: int) -> None:
    """`earned_here` is the exact condition `/sales` applies when it follows an account."""
    with session_scope() as session:
        found = session.scalars(select(Sale).where(reconciliation.earned_here())).all()
        assert [row.id for row in found] == [sold_to_the_wrong_buyer]
        by_mine = session.scalars(select(Sale).where(reconciliation.earned_by(MINE))).all()
        assert [row.id for row in by_mine] == [sold_to_the_wrong_buyer]


# ------------------------------------------------------------- the buyer is corrected


def test_the_receipt_is_read_as_a_receipt() -> None:
    """Before anything else: the message TG-LioN sent says what this test thinks it says."""
    event = parse_event(RECEIPT)
    assert event is not None
    assert event.kind is EventKind.RECEIVED
    assert event.phone == PHONE
    assert event.price_cents == 90


def test_the_buyer_that_actually_received_it_takes_the_sale(
    sold_to_the_wrong_buyer: int,
) -> None:
    """The whole point. One sale, moved to the buyer whose own chat proves it."""
    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        assert sale.buyer_id == get_buyer(session, RIGHT).id, "the record named TG-LioN"
        assert sale.verified_at is None, "moving a sale is not crediting it"


def test_it_is_the_same_sale_and_the_same_offer(sold_to_the_wrong_buyer: int) -> None:
    """Not a second sale, and not a second offer.

    Reconciliation's answer to a number it cannot place is to reconstruct an offer for it, and
    that is what it did here: a settled offer at the same minute as the operator's own, for the
    same phone, with no sale on it. Two rows for one hand-over is how a number gets sold twice
    on paper.
    """
    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        sales = session.scalars(select(Sale).where(Sale.account_phone == PHONE)).all()
        assert len(sales) == 1, "one hand-over is one sale"
        offers = session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()
        assert len(offers) == 1, "and one offer — the one the operator started"
        assert offers[0].id == sales[0].offer_id
        assert offers[0].buyer_id == sales[0].buyer_id, "the offer moves with its sale"
        assert offers[0].source == "manual", "it is still the hand sale it always was"


def test_the_quote_moves_with_the_sale(sold_to_the_wrong_buyer: int) -> None:
    """A quote is a claim about what *this* buyer advertises.

    The one on the row was NewOne's, read off NewOne's price list when the sale was recorded.
    Leaving it there would have the Sales page compare TG-LioN's payment against a number
    TG-LioN never published, which is the one comparison `quoted_price_cents` exists to make.
    """
    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).quoted_price_cents == 120

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).quoted_price_cents == 90


def test_the_price_the_operator_typed_is_left_for_the_credit_to_settle(
    sold_to_the_wrong_buyer: int,
) -> None:
    """B19: a correction is a new row, and the existing one is already written on credit.

    $1.20 was booked against a buyer that turned out not to be the buyer. Rewriting it here
    would be this module deciding what a sale is worth from a receipt; letting the credit do it
    keeps the difference visible as a `SaleAdjustment`, which is where every other price
    disagreement in this application is recorded.
    """
    _read(HANDED_OVER, CODE_ASKED, RECEIPT)
    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).price_cents == 120

    _read(CREDITED)

    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        assert sale.verified_at is not None, "TG-LioN paid, against a sale that is now its own"
        assert sale.price_cents == 90
        adjustments = session.scalars(
            select(SaleAdjustment).where(SaleAdjustment.sale_id == sale.id)
        ).all()
        assert [row.delta_cents for row in adjustments] == [-30]


def test_the_account_it_went_through_survives_the_move(sold_to_the_wrong_buyer: int) -> None:
    """The two halves meet: a corrected sale is still a sale the Sales page can find."""
    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        found = session.scalars(select(Sale).where(reconciliation.earned_by(MINE))).all()
        assert [row.id for row in found] == [sold_to_the_wrong_buyer]


def test_the_correction_is_reported_rather_than_done_quietly(
    sold_to_the_wrong_buyer: int,
) -> None:
    """Money changed hands between two buyers' ledgers. The pass has to say so."""
    report = _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    assert PHONE in report.sales_rebooked
    assert "rebooked" in report.summary or "moved" in report.summary


def test_the_correction_is_audited_with_both_buyers(sold_to_the_wrong_buyer: int) -> None:
    from app.server.infra.models import AuditEvent

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        row = session.scalar(select(AuditEvent).where(AuditEvent.action == "sale.buyer_corrected"))
        assert row is not None
        assert row.after["from"] == WRONG
        assert row.after["to"] == RIGHT
        assert row.after["phone"] == PHONE


# ------------------------------------------------------------------ and when not to


def test_a_sale_the_named_buyer_knows_about_is_left_alone(
    sold_to_the_wrong_buyer: int,
) -> None:
    """Two buyers both naming one number is not a mistake this app can resolve.

    It is the shape of a number that was offered twice, and picking one of them on a rule
    would be inventing an answer to a question the record does not settle.
    """
    _on_record(WRONG, f"[🇻🇪]-Send Code +{PHONE}")

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        assert sale.buyer_id == get_buyer(session, WRONG).id, "NewOne's chat names it too"


def test_a_buyer_that_already_has_a_sale_for_the_number_takes_no_other(
    sold_to_the_wrong_buyer: int,
) -> None:
    """`sales` is unique on (buyer, phone), so a second one here is not even writable.

    It is also not a mistake to repair: TG-LioN already has this number on its own books, and
    the row filed under NewOne is a different question — a number that looks sold twice, which
    wants a person.
    """
    with session_scope() as session:
        buyer = get_buyer(session, RIGHT)
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone=PHONE,
                account_country_iso="ve",
                price_cents=90,
                quoted_price_cents=90,
                price_source="bot_field",
                sold_at=utcnow(),
                source="buyer_history",
            )
        )

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id
        assert len(session.scalars(select(Sale).where(Sale.account_phone == PHONE)).all()) == 2


def test_two_open_hand_sales_for_one_number_move_neither(
    sold_to_the_wrong_buyer: int,
) -> None:
    """One number with two open hand sales under two buyers is not a dropdown mistake — it is
    a number that appears to have been sold twice. Choosing between them on a rule would be
    inventing the answer this whole path refuses to invent."""
    with session_scope() as session:
        third = get_buyer(session, "botstar")
        offer = Offer(
            account_phone=PHONE,
            buyer_id=third.id,
            source="manual",
            dry_run=False,
            queued_at=utcnow(),
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=third.id,
                account_phone=PHONE,
                account_country_iso="ve",
                price_cents=60,
                price_source="manual",
                sold_at=utcnow(),
                source="manual",
            )
        )

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id
        others = session.scalars(
            select(Sale).where(Sale.account_phone == PHONE, Sale.id != sold_to_the_wrong_buyer)
        ).all()
        assert [row.buyer_id for row in others] == [get_buyer(session, "botstar").id]


def test_a_credited_sale_is_never_moved(sold_to_the_wrong_buyer: int) -> None:
    """A verified sale has been counted against a buyer's balance. That is not a typo any more."""
    with session_scope() as session:
        session.get(Sale, sold_to_the_wrong_buyer).verified_at = utcnow()

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id


def test_a_refused_sale_is_never_moved(sold_to_the_wrong_buyer: int) -> None:
    """Closed is closed. A refusal is an outcome, not a pending expectation to re-file."""
    with session_scope() as session:
        session.get(Sale, sold_to_the_wrong_buyer).rejected_at = utcnow()

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id


def test_a_sale_the_app_made_itself_is_never_moved(data_dir: Path, tmp_path: Path) -> None:
    """The mistake this repairs is a dropdown. A run offers to the buyer it ran against, and
    there is no field for the operator to get wrong — so a sale the app made is never
    re-filed, whatever some other buyer's chat happens to mention."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        _seller(session)
        _sellable(session)
        sale_id = manual_sales.record(
            session, PHONE, buyer_key=WRONG, price_cents=120, sign_out=False
        )["sale_id"]
        # The same row, as a run would have written it.
        sale = session.get(Sale, sale_id)
        sale.source = "app"
        session.get(Offer, sale.offer_id).source = "app"

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        assert session.get(Sale, sale_id).buyer_id == get_buyer(session, WRONG).id


def test_a_receipt_from_long_before_the_sale_moves_nothing(
    sold_to_the_wrong_buyer: int,
) -> None:
    """The first read of a chat ingests ninety days at once, every message arriving now and
    describing then. A number is re-imported and sold again (**D41**), so an old receipt for
    the same phone is about a copy that has already gone."""
    _read(RECEIPT, at=utcnow() - timedelta(days=30))

    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id


def test_the_right_buyer_from_the_start_is_untouched(data_dir: Path, tmp_path: Path) -> None:
    """The ordinary case still has to work, and work the way it always did."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        _seller(session)
        _sellable(session)
        # TG-LioN quotes this country, so the sale records a quote of its own.
        buyer = get_buyer(session, RIGHT)
        session.add(BuyerCountryPrice(buyer_id=buyer.id, country_iso="ve", price_cents=90))
        sale_id = manual_sales.record(
            session, PHONE, buyer_key=RIGHT, price_cents=90, sign_out=False
        )["sale_id"]

    _read(HANDED_OVER, CODE_ASKED, RECEIPT)

    with session_scope() as session:
        sale = session.get(Sale, sale_id)
        assert sale.buyer_id == get_buyer(session, RIGHT).id
        assert len(session.scalars(select(Sale).where(Sale.account_phone == PHONE)).all()) == 1
        assert len(session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()) == 1


# ------------------------------------------- the books already written, not just the next ones


def _the_world_before_the_fix() -> None:
    """The operator's own database, as it stood: the receipt read, applied, and stamped, and
    the second offer this bug wrote sitting beside a sale still filed under NewOne.

    Built by hand rather than by running the old code, because the old code is gone. Every row
    here is one the operator's snapshot actually held — offer 1294, `source=buyer_history`,
    buyer TG-LioN, quote 90, no sale on it.
    """
    from app.server.domain.states import OfferState
    from app.server.infra.models import BuyerMessage

    _on_record(RIGHT, RECEIPT)
    with session_scope() as session:
        buyer = get_buyer(session, RIGHT)
        for row in session.scalars(select(BuyerMessage).where(BuyerMessage.buyer_id == buyer.id)):
            row.reconciled_at = utcnow()
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        session.add(
            Offer(
                account_id=account.id,
                account_phone=PHONE,
                buyer_id=buyer.id,
                seller_account_id=session.scalar(
                    select(SellerAccount.id).where(SellerAccount.phone == MINE)
                ),
                state=OfferState.SETTLED,
                dry_run=False,
                source=reconciliation.RECONSTRUCTED,
                quoted_price_cents=90,
                queued_at=utcnow(),
                settled_at=utcnow(),
            )
        )


def test_the_number_the_operator_is_looking_at_is_repaired_too(
    sold_to_the_wrong_buyer: int,
) -> None:
    """The fix has to reach the row that found it, and by the time it existed that row's
    evidence had already been read.

    `reconcile_from_record` applies a message **once** — `reconciled_at` is the record of our
    having acted — and TG-LioN's receipt for this number was ingested six hours before any of
    this was written. It wrote the second offer and was stamped. Left there, the fix would
    repair every mistake but the one the operator is looking at. So the correction is given the
    messages back: `reopen_mistaken_hand_sales` unapplies exactly the ones that name a number
    whose hand sale is filed under a buyer with no record of it, and the ordinary pass applies
    them again through the one implementation rather than a second one written for old rows.
    """
    _the_world_before_the_fix()
    with session_scope() as session:
        assert session.get(Sale, sold_to_the_wrong_buyer).buyer_id == get_buyer(session, WRONG).id
        assert len(session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()) == 2

    with session_scope() as session:
        report = reconciliation.reconcile_from_record(session, get_buyer(session, RIGHT))
        assert report is not None and PHONE in report.sales_rebooked

    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        assert sale.buyer_id == get_buyer(session, RIGHT).id
        assert sale.quoted_price_cents == 90
        offers = session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()
        assert len(offers) == 1, "the offer this bug wrote is folded, not left beside the sale"
        assert offers[0].id == sale.offer_id
        assert offers[0].source == "manual", "the hand sale is still the hand sale it always was"


def test_a_repaired_pass_settles_rather_than_repeating(sold_to_the_wrong_buyer: int) -> None:
    """Unapplying a message to re-read it must not become a message that is re-read for ever."""
    _the_world_before_the_fix()
    with session_scope() as session:
        reconciliation.reconcile_from_record(session, get_buyer(session, RIGHT))

    with session_scope() as session:
        buyer = get_buyer(session, RIGHT)
        assert reconciliation.reopen_mistaken_hand_sales(session, buyer) == 0
        assert reconciliation.reconcile_from_record(session, buyer) is None


def test_a_sale_already_on_the_right_buyer_is_never_reopened(
    data_dir: Path, tmp_path: Path
) -> None:
    """The sweep is one query on books with nothing to repair, and it moves nothing."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        _seller(session)
        _sellable(session)
        manual_sales.record(session, PHONE, buyer_key=RIGHT, price_cents=90, sign_out=False)
    _on_record(RIGHT, RECEIPT)
    with session_scope() as session:
        buyer = get_buyer(session, RIGHT)
        reconciliation.reconcile_from_record(session, buyer)
        assert reconciliation.reopen_mistaken_hand_sales(session, buyer) == 0


# ------------------------------------------------------- the account the sale ended


def test_the_account_names_the_hand_over_that_ended_it(sold_to_the_wrong_buyer: int) -> None:
    """`accounts.sold_offer_id` is what tells the offer that sold a number from an earlier
    attempt on it — `notifications` reads exactly that. Settlement and reconciliation have both
    written it for years; the hand-sale door did not, so an account sold by hand pointed at
    nothing."""
    with session_scope() as session:
        sale = session.get(Sale, sold_to_the_wrong_buyer)
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SOLD
        assert account.sold_offer_id == sale.offer_id


# ------------------------------------------------- what the buyer said, on a sale nobody typed


def test_the_credit_replaces_the_receipt(sold_to_the_wrong_buyer: int) -> None:
    """*Buyer said* asks what the buyer's word about this number **is**, not what it first was.

    A receipt is a promise — *account received, 0.90, wait 18 hrs*. The credit is the answer to
    it. Filled only when blank, the column would go on reading *account received* after the
    money landed, which is the operator's own complaint about it said the other way round.
    """
    _read(HANDED_OVER, CODE_ASKED, RECEIPT)
    with session_scope() as session:
        assert "Account Received" in (
            session.get(Sale, sold_to_the_wrong_buyer).raw_price_line or ""
        )

    _read(CREDITED)

    with session_scope() as session:
        said = session.get(Sale, sold_to_the_wrong_buyer).raw_price_line
        assert said.startswith("🎉"), "the credit is the buyer's last word on this number"
        assert "has been verified" in said
