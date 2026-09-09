"""BOT - STAR states its price on a button, and the record threw it away.

That buyer never puts an amount in message text. Its receipt is
``🇹🇭 Account +66820937389 received!`` and the offer is the *label of the inline button*
underneath — ``You will get 0.32$``. Its credit, hours later, is
``🎉 Congratulations, number +66820937389 confirmed`` with no figure in it at all.

The gateway has always read button labels: ``_to_message`` fills ``Message.buttons`` from
``reply_markup`` and ``history()`` hands them on. ``store_buyer_messages`` dropped them,
because ``buyer_messages`` had a ``text`` column and nowhere to put a button — so the one
place this buyer ever states a price was the one thing the record did not keep, and all 144
of its sales read ``price_source = "unstated"``, $0.00 (SESSION §188).

Two halves are tested here, and the second is the one that bites. Reading a button on the way
in is easy; **filling in the buttons of rows already on record** is what the backlog's
*"a stored `event_kind` is a snapshot of a parser that keeps changing"* is about — it is
exactly how BOT - STAR's 1,673 messages sat at ``event_kind = NULL`` and produced zero sales
in §102.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerMessage, SellerAccount
from app.server.infra.telegram import Message

PEER = 4242
PHONE = "66820937389"

#: The receipt, as it arrives. The amount is nowhere in it.
RECEIPT = (
    "🇹🇭 Account +66820937389 received!\n"
    "❗️ To confirm the account, please log out\n"
    " then return to the bot and use the button below"
)
#: The offer, as the buyer actually states it.
OFFER_BUTTON = "You will get 0.32$"


# ---------------------------------------------------------------- the parser


def test_a_botstar_receipt_reads_its_price_from_the_button() -> None:
    """The whole point: the button is the only place the offer is ever named."""
    event = parse_event(RECEIPT, buttons=(OFFER_BUTTON,))
    assert event is not None
    assert event.kind is EventKind.RECEIVED
    assert event.phone == PHONE
    assert event.price_cents == 32


def test_the_same_receipt_with_no_buttons_still_names_no_price() -> None:
    """Unchanged behaviour where there is nothing to read — never a zero, which would read
    as *free* rather than as *not stated*."""
    event = parse_event(RECEIPT)
    assert event is not None
    assert event.kind is EventKind.RECEIVED
    assert event.price_cents is None


def test_a_button_that_is_not_an_offer_is_not_a_price() -> None:
    """`Cancel` and `Help` sit on the same markup. Only the offer names money."""
    event = parse_event(RECEIPT, buttons=("Cancel", "Help", "📊 Statistics"))
    assert event is not None
    assert event.price_cents is None


def test_the_offer_button_is_read_whichever_position_it_sits_in() -> None:
    event = parse_event(RECEIPT, buttons=("Cancel", OFFER_BUTTON, "Help"))
    assert event is not None
    assert event.price_cents == 32


def test_a_button_price_is_read_for_a_whole_dollar_too() -> None:
    """`1$` and `0.32$` are the same shape; the cents-only reading of `.5$` is a known
    parser edge and is not what this covers."""
    event = parse_event(RECEIPT, buttons=("You will get 1$",))
    assert event is not None
    assert event.price_cents == 100


# ------------------------------------------------------------- what is stored


def _seed(session) -> tuple[Buyer, SellerAccount]:
    buyer = Buyer(
        key="botstar",
        display_name="BOT - STAR",
        bot_handle="@STTAR1_BOT",
        peer_id=PEER,
        commands={"prices": "/cap"},
        active=True,
    )
    seller = SellerAccount(
        phone="8801351643115", authorized=True, active=True, session_path="/vault/seller"
    )
    session.add_all([buyer, seller])
    session.flush()
    return buyer, seller


def _msg(mid: int, *, buttons: tuple[str, ...] = (), text: str = RECEIPT) -> Message:
    at = (utcnow() - timedelta(minutes=5)).astimezone(UTC).isoformat()
    return Message(id=mid, peer_id=PEER, text=text, at=at, outgoing=False, buttons=buttons)


def test_store_buyer_messages_keeps_the_buttons(data_dir) -> None:
    from app.server.services.buyer_history import store_buyer_messages

    with session_scope() as session:
        buyer, seller = _seed(session)
        store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller.id,
            peer_id=PEER,
            messages=[_msg(1, buttons=(OFFER_BUTTON,))],
        )
        session.flush()
        row = session.query(BuyerMessage).one()
        assert list(row.buttons or []) == [OFFER_BUTTON]
        assert row.event_kind == EventKind.RECEIVED.value
        assert row.price_cents == 32


def test_a_stored_row_that_gains_buttons_is_re_annotated(data_dir) -> None:
    """The half that matters for the 144 sales already on record.

    The row was stored before the record had anywhere to put a button, so it carries the
    receipt and no price. When the five-minute top-up re-reads that message and the buttons
    arrive, the row must gain them, be re-annotated, and have ``reconciled_at`` cleared so
    the record pass applies the price it now knows.
    """
    from app.server.services.buyer_history import store_buyer_messages

    with session_scope() as session:
        buyer, seller = _seed(session)
        store_buyer_messages(
            session, buyer=buyer, seller_id=seller.id, peer_id=PEER, messages=[_msg(1)]
        )
        session.flush()
        row = session.query(BuyerMessage).one()
        assert row.price_cents is None, "nothing to read yet"
        row.reconciled_at = utcnow()  # the record pass has already been over it
        session.flush()

        store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller.id,
            peer_id=PEER,
            messages=[_msg(1, buttons=(OFFER_BUTTON,))],
        )
        session.flush()

        rows = session.query(BuyerMessage).all()
        assert len(rows) == 1, "a re-read stores nothing twice"
        assert list(rows[0].buttons or []) == [OFFER_BUTTON]
        assert rows[0].price_cents == 32
        assert rows[0].reconciled_at is None, "the meaning changed, so it must be re-applied"


def test_a_re_read_that_adds_nothing_leaves_the_row_alone(data_dir) -> None:
    """Idempotence: the same message with the same buttons is not churn, and must not
    clear ``reconciled_at`` and cause the whole record to be re-applied every five minutes."""
    from app.server.services.buyer_history import store_buyer_messages

    with session_scope() as session:
        buyer, seller = _seed(session)
        store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller.id,
            peer_id=PEER,
            messages=[_msg(1, buttons=(OFFER_BUTTON,))],
        )
        session.flush()
        marked = utcnow()
        row = session.query(BuyerMessage).one()
        row.reconciled_at = marked
        session.flush()

        store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller.id,
            peer_id=PEER,
            messages=[_msg(1, buttons=(OFFER_BUTTON,))],
        )
        session.flush()
        assert session.query(BuyerMessage).one().reconciled_at is not None


def test_the_backfill_carries_buttons_through(data_dir) -> None:
    """``_as_messages`` rebuilds a ``Message`` from what ``read()`` returned. It dropped the
    buttons, so a full re-read of an old chat would have stored text and thrown the price
    away a second time."""
    from app.server.services.buyer_history import _as_messages

    class Row:
        id = 7
        text = RECEIPT
        at = datetime(2026, 8, 10, 13, 58, 34, tzinfo=UTC).isoformat()
        outgoing = False
        buttons = (OFFER_BUTTON,)

    out = _as_messages([Row()], PEER)
    assert out[0].buttons == (OFFER_BUTTON,)


# ------------------------------------------------- what the sale is booked at

#: The credit, hours later and unprompted. It names no figure — this is the whole problem.
CONFIRM = "🎉 Congratulations, number +66820937389 confirmed"


def test_a_confirmed_sale_with_no_stated_amount_is_booked_at_the_buyers_own_quote(
    data_dir,
) -> None:
    """The receipt quoted 0.32$ on a button for *this* number. The credit names nothing. The
    quote is what that number fetched, and booking zero understates the books by exactly the
    amount the buyer told us."""
    from app.server.infra.models import Sale
    from app.server.services.reconciliation import ingest

    with session_scope() as session:
        buyer, _seller = _seed(session)
        first = datetime(2026, 8, 10, 13, 58, tzinfo=UTC)
        ingest(
            session,
            buyer,
            [(RECEIPT, first, (OFFER_BUTTON,)), (CONFIRM, first + timedelta(hours=3), ())],
        )
        session.flush()
        sale = session.query(Sale).one()
        assert sale.price_cents == 32
        assert sale.price_source == "button"
        assert sale.quoted_price_cents == 32


def test_a_confirmation_with_no_quote_anywhere_still_books_unstated(data_dir) -> None:
    """Never invent one. A credit with nothing behind it is *not stated*, and must not become
    a zero that reads as *free* — nor a guess from today's price list, which is a quote for
    today and not for the day this sold."""
    from app.server.infra.models import Sale
    from app.server.services.reconciliation import ingest

    with session_scope() as session:
        buyer, _seller = _seed(session)
        ingest(session, buyer, [(CONFIRM, datetime(2026, 8, 10, 17, 0, tzinfo=UTC), ())])
        session.flush()
        sale = session.query(Sale).one()
        assert sale.price_cents == 0
        assert sale.price_source == "unstated"


def test_a_credit_that_names_its_own_figure_still_wins(data_dir) -> None:
    """The guard on the branch above: where the buyer states the money in the credit itself,
    that is the money — the quote is only ever the fallback, never an override."""
    from app.server.infra.models import Sale
    from app.server.services.reconciliation import ingest

    with session_scope() as session:
        buyer, _seller = _seed(session)
        first = datetime(2026, 8, 10, 13, 58, tzinfo=UTC)
        # TG-Lion's shape, which states the money in the credit itself.
        credit = "congrats +66820937389 add 0.70$"
        ingest(
            session,
            buyer,
            [(RECEIPT, first, (OFFER_BUTTON,)), (credit, first + timedelta(hours=3), ())],
        )
        session.flush()
        sale = session.query(Sale).one()
        assert sale.price_source == "bot_field"
        assert sale.price_cents == 70, "the credit's own figure, not the button's quote"
