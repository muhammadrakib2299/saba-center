# ruff: noqa: F811 — see the import of `delivery` below
"""A receipt known only from the buyer's chat holds the number back (**D140**).

D140 holds a number a buyer has: a sale it has not refused, or a receipt nothing has closed. The
receipt was read from ``Offer.handover_ack_at``, which only a selling run of this app writes. On a
PC whose books are rebuilt from the buyers' chats there is no such run, so a number TG GET had
answered *Account received* for, or *Please wait 24 hours*, was imported as ordinary stock and
dialled.

Found on 2026-12-23, in the owner's own imports. Held here:

* the buyer's newest word about the number decides: it took it, it is waiting for it or it paid
  for it, and the number is held; it refused it, and the number is free;
* a sale a person marked refused after that word gives the number back, an older one does not;
* a hand-over of our own runs is still judged by its own offer;
* the hold outlives the messages, which go when their Telegram account is deleted;
* nothing is written to say so: a receipt read in a chat must never look like one of our own
  hand-overs, because those are owed a sign-out.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select
from test_a_number_already_sold_is_held_back import _buyer
from test_the_same_dead_session_is_not_imported_twice import (
    ALIVE,
    DEAD,
    _account,
    _import,
    _proofs_queued_for,
    delivery,  # noqa: F401
)

from app.server.domain.states import Availability, OfferState, SellerRole, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, BuyerMessage, Offer, Sale, SellerAccount
from app.server.infra.telegram import Message
from app.server.services import buyer_history, inventory, ledger, possession, reconciliation

#: The number the chat is about, and one of the same delivery that no chat names.
THEIRS, OURS = ALIVE, DEAD
NUMBER = "+" + THEIRS.lstrip("+")
SELLER = "8801700000001"
BEGAN = utcnow() - timedelta(days=2)

# TG GET's own words (tests of the parser hold the wording; the numbers here are the tests').
RECEIVED = (
    f"📥 - Account received - Number • {NUMBER} [ 🇵🇹 ] - Price ( 0.65 ) ! Account will be "
    "automatically verified after 3600 seconds •"
)
WAIT = (
    f"❗ Cannot verify the account with number {NUMBER}, you have an active session you haven't "
    "logged out from. Please wait 24 hours to verify the number ⏰•"
)
PAID = (
    f"🎉 Congratulations, the number {NUMBER} has been verified and 0.65$ has been added to your "
    "balance"
)
REFUSED = f"📵 | Number {NUMBER} 🇲🇽 rejected due to spam!\n🔓 : TGX0gQ"


def _the_chat_says(*texts: str, began=BEGAN, applied: bool = True) -> None:
    """The buyer's messages, an hour apart, stored and applied as the history sync does it."""
    with session_scope() as session:
        buyer = _buyer(session, "tg_get2", "TG GET")
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == SELLER))
        if seller is None:
            seller = SellerAccount(
                phone=SELLER, label="ours", authorized=True, active=True, role=SellerRole.BOTH
            )
            session.add(seller)
            session.flush()
        first = len(session.scalars(select(BuyerMessage.id)).all()) + 1
        buyer_history.store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller.id,
            peer_id=77,
            messages=[
                Message(
                    id=first + n,
                    peer_id=77,
                    text=text,
                    at=(began + timedelta(hours=n)).isoformat(),
                )
                for n, text in enumerate(texts)
            ],
            floor=None,
        )
        session.flush()
        if applied:
            reconciliation.reconcile_from_record(session, buyer)


def _held() -> ledger.SoldBefore | None:
    with session_scope() as session:
        return ledger.sold_before(session, [THEIRS, OURS]).get(THEIRS)


def _a_sale_marked_refused(at) -> None:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone=THEIRS,
                price_cents=65,
                sold_at=BEGAN - timedelta(days=5),
                rejected_at=at,
                source="manual",
            )
        )


# ------------------------------------------------------------------------- at import


@pytest.mark.parametrize("words", [(RECEIVED,), (RECEIVED, WAIT), (WAIT,)])
def test_a_number_the_buyer_says_it_has_is_set_aside_and_not_dialled(delivery: Path, words):
    _the_chat_says(*words)

    _import(delivery, verify=True)

    account = _account(THEIRS)
    assert _proofs_queued_for(THEIRS) == 0, "a number a buyer has was queued to be dialled"
    assert account.availability is Availability.QUARANTINED, "it went into stock to be sold"
    assert "TG GET" in account.notes and f"{BEGAN:%d %b %Y}" in account.notes
    # The other number of the delivery goes on as it always did.
    assert _account(OURS).availability is Availability.UNVERIFIED
    assert _proofs_queued_for(OURS) == 1


def test_a_number_the_buyer_refused_is_ordinary_stock(delivery: Path):
    _the_chat_says(RECEIVED, REFUSED)

    _import(delivery, verify=True)

    assert _account(THEIRS).availability is Availability.UNVERIFIED
    assert _proofs_queued_for(THEIRS) == 1


# ------------------------------------------------------------------ which word decides


@pytest.mark.parametrize(
    ("words", "has_it"),
    [
        ((RECEIVED,), True),
        ((RECEIVED, WAIT), True),
        ((RECEIVED, REFUSED), False),
        ((RECEIVED, WAIT, REFUSED), False),
        ((RECEIVED, REFUSED, RECEIVED), True),
    ],
)
def test_the_newest_word_decides(delivery: Path, words, has_it: bool):
    _the_chat_says(*words)

    assert (_held() is not None) is has_it


def test_a_payment_not_yet_in_the_books_holds_it_too(delivery: Path):
    """The history is stored first and applied after it; an import can fall between the two."""
    _the_chat_says(PAID, applied=False)
    with session_scope() as session:
        assert session.scalars(select(BuyerMessage.event_kind)).all() == ["sold"], "the premise"
        assert session.scalars(select(Sale.id)).all() == []

    assert _held() is not None


def test_the_chat_outranks_the_offer_written_from_it(delivery: Path):
    """A receipt read in the chat, then a hand-over of ours that the buyer refuses: the refusal
    lands on our offer, and the older one still has no verdict. The number is free."""
    _the_chat_says(RECEIVED)
    with session_scope() as session:
        session.add(
            Offer(
                account_phone=THEIRS,
                buyer_id=_buyer(session, "tg_get2", "TG GET").id,
                dry_run=False,
                state=OfferState.NEEDS_ATTENTION,
                verdict=Verdict.UNKNOWN,
                queued_at=utcnow() - timedelta(hours=1),
            )
        )
    _the_chat_says(REFUSED, began=utcnow() - timedelta(minutes=30))
    with session_scope() as session:
        verdicts = [offer.verdict for offer in session.scalars(select(Offer).order_by(Offer.id))]
    assert verdicts == [None, Verdict.REJECTED], "the premise"

    assert _held() is None


def test_a_sale_marked_refused_since_gives_the_number_back(delivery: Path):
    _the_chat_says(RECEIVED)
    assert _held() is not None, "the premise: held"

    _a_sale_marked_refused(at=utcnow())

    assert _held() is None


def test_a_refusal_older_than_the_receipt_gives_nothing_back(delivery: Path):
    _the_chat_says(RECEIVED)
    _a_sale_marked_refused(at=BEGAN - timedelta(days=4))

    assert _held() is not None


def test_a_hand_over_of_our_own_is_judged_by_its_own_offer(delivery: Path):
    """A run that was aborted closed its receipt; the same receipt in the chat re-opens nothing."""
    with session_scope() as session:
        session.add(
            Offer(
                account_phone=THEIRS,
                buyer_id=_buyer(session, "tg_get2", "TG GET").id,
                dry_run=False,
                state=OfferState.ABORTED,
                verdict=Verdict.UNKNOWN,
                queued_at=BEGAN - timedelta(minutes=1),
                handover_ack_at=BEGAN + timedelta(seconds=2),
            )
        )
    _the_chat_says(RECEIVED)

    assert _held() is None


def test_another_buyers_refusal_is_not_this_ones(delivery: Path):
    _the_chat_says(RECEIVED)
    with session_scope() as session:
        other = _buyer(session)
        session.add(
            Sale(
                buyer_id=other.id,
                account_phone=THEIRS,
                price_cents=45,
                sold_at=utcnow(),
                rejected_at=utcnow(),
                source="manual",
            )
        )

    held = _held()
    assert held is not None and held.buyer_name == "TG GET"


def test_what_another_buyer_says_later_is_not_this_ones_word(delivery: Path):
    """One buyer took the number; another one, offered it since, refused it. The first has it."""
    _the_chat_says(RECEIVED)
    with session_scope() as session:
        theirs = session.scalar(select(BuyerMessage))
        session.add(
            BuyerMessage(
                buyer_id=_buyer(session).id,
                seller_account_id=theirs.seller_account_id,
                peer_id=88,
                message_id=1,
                sent_at=utcnow(),
                outgoing=False,
                text="refused",
                event_kind="rejected",
                event_phone=theirs.event_phone,
            )
        )

    held = _held()
    assert held is not None and held.buyer_name == "TG GET"


@pytest.mark.parametrize("says", ["received", "rejected"])
def test_what_we_wrote_ourselves_is_not_the_buyers_word(delivery: Path, says: str):
    """The store never classifies our own messages. A row that came to be is still not asked."""
    _the_chat_says(RECEIVED)
    with session_scope() as session:
        theirs = session.scalar(select(BuyerMessage))
        session.add(
            BuyerMessage(
                buyer_id=theirs.buyer_id,
                seller_account_id=theirs.seller_account_id,
                peer_id=theirs.peer_id,
                message_id=99,
                sent_at=utcnow(),
                outgoing=True,
                text="pasted",
                event_kind=says,
                event_phone=THEIRS if says == "rejected" else OURS,
            )
        )
    with session_scope() as session:
        held = ledger.sold_before(session, [THEIRS, OURS])

    assert set(held) == {THEIRS}


# ----------------------------------------------- when the messages themselves are gone


@pytest.mark.parametrize(
    ("words", "has_it"),
    [((RECEIVED,), True), ((RECEIVED, WAIT), True), ((RECEIVED, REFUSED), False)],
)
def test_the_hold_outlives_the_telegram_account_it_was_read_with(
    delivery: Path, words, has_it: bool
):
    """Deleting a connected account takes its messages along; the buyer still has the number."""
    _the_chat_says(*words)
    with session_scope() as session:
        session.execute(delete(BuyerMessage))

    assert (_held() is not None) is has_it


# --------------------------------------------------------------------- what is not done


def test_the_receipt_is_not_written_as_a_hand_over_of_ours(delivery: Path):
    """``handover_ack_at`` is what makes an offer owe a sign-out. No sign-out is owed here."""
    _the_chat_says(RECEIVED, WAIT)
    _import(delivery)

    with session_scope() as session:
        (offer,) = session.scalars(select(Offer)).all()
        assert offer.handover_ack_at is None and offer.signed_out is False
        possession.sweep(session)
        assert offer.state is OfferState.SETTLED


def test_the_button_and_the_door_know_it_too(delivery: Path):
    """*Fresh exit · N* asks in SQL what the door asks of the books: the two agree."""
    _the_chat_says(RECEIVED)
    _import(delivery)
    with session_scope() as session:
        for account in session.scalars(select(Account)):
            account.verify_result = "unreachable"

    with session_scope() as session:
        reached = set(
            session.scalars(select(Account.phone).where(*inventory.fresh_exit_can_reach()))
        )
    assert reached == {OURS}


def test_the_question_does_not_read_the_messages_once_for_each_account(delivery: Path):
    """Inventory asks it every few seconds. The first form looked for a newer message once per
    message, for each account: 8.6 seconds over 20,000 messages. Asked of SQLite's own plan."""
    with session_scope() as session:
        asked = select(Account.id).where(*inventory.fresh_exit_can_reach())
        sql = asked.compile(session.get_bind(), compile_kwargs={"literal_binds": True})
        plan = session.connection().exec_driver_sql(f"EXPLAIN QUERY PLAN {sql}").all()

    steps = {step: (parent, words) for step, parent, _, words in plan}
    readings = [step for step, (_, words) in steps.items() if " buyer_messages" in words]
    assert readings, "the premise: the messages are read"
    for step in readings:
        while step in steps:
            step, words = steps[step]
            assert not words.startswith("CORRELATED"), [row[3] for row in plan]
