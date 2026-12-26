"""One number, one sale, per buyer — written, re-opened, or refused.

``sales`` holds one row per number per buyer (``uq_sales_buyer_account_phone``, migration
``b8d4f6a20c37``): reconciliation finds a buyer's credit by the pair (``_find_sale``), and two
rows for one pair left a credit finalising the older while the newer stayed pending for ever.

Two doors book a sale — the run's (``settlement.settle``) and the hand sale's
(``manual_sales.record``) — and both looked the sale up by its *offer* alone. So the second sale
of one number to one buyer wrote a second row and met the index as an ``IntegrityError``. At the
run's door that was the worst moment for it: **after** the number and its login code had gone
over, so the run died with a SQL string for a reason, the rest of the batch went unoffered, and
the account sat *held · awaiting sign-out* with no retry that could ever pass. Both ways there
are documented workflows: a refusal after the hand-over, released and re-offered; and a sign-out
that failed, released and re-offered.

This module is the one place that books a pair's sale, so the two doors cannot disagree:

* **no row for the pair** — written, as it always was;
* **a row the buyer refused, or one still pending** — *re-opened* for the offer that sold the
  number this time. The refusal or the failed sign-out was about the earlier hand-over; the row
  now describes the sale that stands, and a price that differs is booked as an adjustment
  (**B19**), never by editing the figure booked first;
* **a row the buyer has paid** — refused, in words. A credit is the end of a pair's story, and
  rewriting a paid sale's provenance — or signing an account out on the strength of somebody
  else's sale — is not this module's to decide (**I9**). Pre-flight asks the same question
  before a byte is sent (:func:`paid_sale`), so at a door this is the belt to that brace.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.money import format_cents
from ..domain.states import OfferState
from ..infra.db import iso_millis
from ..infra.models import Buyer, BuyerMessage, Offer, Sale, SaleAdjustment
from . import audit

#: The word a sale carries when its buyer never named a figure (BOT - STAR's confirmations).
#: The same stored word as ``price_history.UNSTATED`` and the Sales routes' — kept here rather
#: than imported, because ``price_history`` imports ``reconciliation``, which books through this
#: module.
UNSTATED = "unstated"

#: The refusal's code, at either door and in the run console.
ALREADY_SOLD = "settlement.already_sold_to_this_buyer"


class AlreadySold(ConflictError):
    """The buyer has already paid for this number. Nothing was written."""

    code = ALREADY_SOLD


class SaleWriteRaced(ConflictError):
    """Another writer booked this pair's sale between the look-up and the write.

    SQLite takes one writer at a time, so this needs two jobs on one number in the same instant
    — the worker's door and the record pass, say. Nothing was written; asking again finds the
    row the other writer left, and answers from it.
    """

    code = "settlement.sale_conflict"


@dataclass(frozen=True, slots=True)
class Booked:
    sale: Sale
    reopened: bool = False
    """The pair's existing row was re-opened for this offer, rather than written or resumed."""
    delta_cents: int = 0
    """The adjustment the re-opening booked (**B19**); ``0`` when the price did not move."""


def sale_for_pair(session: Session, buyer_id: int, phone: str) -> Sale | None:
    """The pair's one row, whatever has happened to it."""
    return session.scalar(
        select(Sale).where(Sale.buyer_id == buyer_id, Sale.account_phone == phone)
    )


def paid_sale(
    session: Session, buyer_id: int, phone: str, *, besides_offer: int | None = None
) -> Sale | None:
    """A sale of this number that this buyer has **paid** for — the end of the pair's story.

    ``besides_offer`` leaves out the asking offer's own row: a credit the record pass read for
    *this* offer before its sign-out ran is this sale, not another one.
    """
    sale = sale_for_pair(session, buyer_id, phone)
    if sale is None or sale.verified_at is None:
        return None
    if besides_offer is not None and sale.offer_id == besides_offer:
        return None
    return sale


@dataclass(frozen=True, slots=True)
class SoldBefore:
    """A buyer that has this number: a sale it has not refused, or a receipt still open."""

    phone: str
    buyer_id: int
    buyer_name: str
    at: datetime | None
    sale_id: int | None = None
    offer_id: int | None = None
    in_the_chat: bool = False
    """Known from the buyer's own chat alone: no run of this app handed the number over."""
    learned_at: datetime | None = None
    """When this PC wrote it down. A chat is read long after it was written, so ``at`` can be
    days before anybody here could know of it (**D263**)."""

    @property
    def words(self) -> str:
        """The reason, naming the buyer and when — read on the row, the preview and the note."""
        when = f" on {self.at:%d %b %Y}" if self.at is not None else ""
        if self.sale_id is not None:
            return f"sold to {self.buyer_name}{when} (sale #{self.sale_id})"
        if self.in_the_chat:
            return f"handed to {self.buyer_name}{when} by its own chat, and not given back since"
        return f"handed to {self.buyer_name}{when} and not settled (offer #{self.offer_id})"


#: The buyer's own word that it did not keep a number it acknowledged — the verdicts that
#: close an open receipt (`selling.BUYER_DID_NOT_TAKE_IT`, kept here because `selling`
#: imports this module).
_RECEIPT_CLOSED_BY = ("rejected", "duplicate", "country_full", "needs_2fa", "failed")

#: What a buyer's own chat can say about who has a number (``BuyerMessage.event_kind``): it took
#: it, it is waiting to verify it, it paid for it — and the three ways it gives one back.
_THE_CHAT_SAYS_IT_HAS = ("received", "blocked", "sold")
_THE_CHAT_SAYS_WHO_HAS = (*_THE_CHAT_SAYS_IT_HAS, "rejected", "frozen", "deleted")


# The four ways a buyer has a number, each once, as conditions on its own table. `sold_before`
# reads them for a list of numbers and `a_buyer_has` for a query over accounts, so the two cannot
# come to differ.


def _a_standing_sale() -> tuple:
    """A sale that buyer has not refused."""
    return (Sale.rejected_at.is_(None),)


def _an_open_receipt() -> tuple:
    """A hand-over of our own that the buyer acknowledged and nothing has closed."""
    return (
        Offer.handover_ack_at.is_not(None),
        Offer.dry_run.is_(False),
        Offer.state != OfferState.ABORTED,
        or_(Offer.verdict.is_(None), Offer.verdict.notin_(_RECEIPT_CLOSED_BY)),
        ~select(Sale.id).where(Sale.offer_id == Offer.id).correlate(Offer).exists(),
    )


def _newest_words(*only):
    """Each buyer's newest word about each number that says who has it, one row for each pair.

    Numbered in one pass over the messages, which no index of numbers serves. Asked message by
    message, *is there a newer one?* took 8.6 seconds over 20,000 messages, in a count that
    Inventory reads every few seconds. ``only`` narrows it before the numbering.
    """
    newest_first = func.row_number().over(
        partition_by=(BuyerMessage.buyer_id, BuyerMessage.event_phone),
        order_by=(BuyerMessage.sent_at.desc(), BuyerMessage.id.desc()),
    )
    return (
        select(
            BuyerMessage.buyer_id,
            BuyerMessage.event_phone.label("phone"),
            BuyerMessage.sent_at,
            BuyerMessage.created_at,
            BuyerMessage.event_kind,
            newest_first.label("place"),
        )
        .where(
            BuyerMessage.outgoing.is_(False),
            BuyerMessage.event_phone.is_not(None),
            BuyerMessage.event_kind.in_(_THE_CHAT_SAYS_WHO_HAS),
            *only,
        )
        .correlate(None)
        .subquery()
    )


def _a_receipt_in_the_chat(word) -> tuple:
    """The buyer's newest word about the number, in its own chat, is that it has it.

    A PC whose books are rebuilt from the chats has no run that handed the number over, so
    :func:`_an_open_receipt` finds nothing there (``bugs.md``, 2026-12-23). Read from the messages
    and written nowhere: ``handover_ack_at`` on such an offer would make it look like a hand-over
    of ours, and those are owed a sign-out.

    Not while something later answers it: a sale a person marked refused since, or an offer of
    our own that read this same receipt and is judged by its own state.

    ``word`` is :func:`_newest_words`.
    """
    return (
        word.c.place == 1,
        word.c.event_kind.in_(_THE_CHAT_SAYS_IT_HAS),
        ~select(Sale.id)
        .where(
            Sale.buyer_id == word.c.buyer_id,
            Sale.account_phone == word.c.phone,
            Sale.rejected_at >= word.c.sent_at,
        )
        .correlate(word)
        .exists(),
        ~select(Offer.id)
        .where(
            Offer.buyer_id == word.c.buyer_id,
            Offer.account_phone == word.c.phone,
            Offer.dry_run.is_(False),
            Offer.handover_ack_at >= word.c.sent_at,
        )
        .correlate(word)
        .exists(),
    )


def _pair(buyer_id, phone):
    """A buyer and a number as one value. SQLite reads a list of single values once; one of pairs
    it walks again for every pair that is not in it."""
    return cast(buyer_id, String) + ":" + phone


def _a_receipt_whose_chat_is_gone(*only) -> tuple:
    """The offer the record pass wrote for such a receipt, once its messages are gone.

    Deleting a connected account takes its messages along, and the buyer still has the number.
    The offer stays, with no verdict or with *wait 24 hours* on it. While a message is on record,
    the message decides. ``only`` narrows the messages looked through.
    """
    return (
        Offer.source == "buyer_history",  # `reconciliation.RECONSTRUCTED`, which imports this
        Offer.dry_run.is_(False),
        or_(Offer.verdict.is_(None), Offer.verdict == "blocked"),
        ~select(Sale.id)
        .where(Sale.buyer_id == Offer.buyer_id, Sale.account_phone == Offer.account_phone)
        .correlate(Offer)
        .exists(),
        _pair(Offer.buyer_id, Offer.account_phone).not_in(
            select(_pair(BuyerMessage.buyer_id, BuyerMessage.event_phone))
            .where(
                BuyerMessage.event_phone.is_not(None),
                BuyerMessage.event_kind.in_(_THE_CHAT_SAYS_WHO_HAS),
                *only,
            )
            .correlate(None)
        ),
    )


def a_buyer_has(phone):
    """:func:`sold_before` as SQL, for a query over accounts: ``phone`` is that query's column.

    Four lists of numbers, each read once for the whole query and not once for each account.
    """
    word = _newest_words()
    return or_(
        *(
            phone.in_(select(number).where(*conditions).correlate(None))
            for number, conditions in (
                (Sale.account_phone, _a_standing_sale()),
                (Offer.account_phone, _an_open_receipt()),
                (word.c.phone, _a_receipt_in_the_chat(word)),
                (Offer.account_phone, _a_receipt_whose_chat_is_gone()),
            )
        )
    )


def sold_before(
    session: Session,
    phones: list[str],
    *,
    besides_buyer: int | None = None,
    receipts: bool = True,
) -> dict[str, SoldBefore]:
    """The numbers a buyer already has, and which buyer (**D140**, the owner, 2026-11-18).

    *Has* is a sale that buyer has not refused — paid, waiting or blocked: refused is the one
    state in which the number came back — and, with ``receipts``, an **open receipt**: the buyer
    acknowledged the number on an offer that no refusal, no abort and no sale has closed (a
    sale, where there is one, answers for its offer), or in its own chat, where no run of ours
    handed it over (2026-12-23). The newest one names the number.

    ``besides_buyer`` leaves that buyer out: its own waiting sale is finished by a re-offer to
    it (`book` re-opens the pair's row), and its own paid sale is :func:`paid_sale`'s refusal.

    Asked of the books alone — never of ``imported_at``, which a re-import over a dead row
    does not move.

    *The newest* is the latest of the sales and the receipts together, by when each happened
    (the review of the merge, 2026-11-18, finding 6). The receipts were kept oldest first
    (``setdefault``), and behind any sale however old: the reason on an import's set-aside row
    named a buyer the number had moved on from.
    """
    out: dict[str, SoldBefore] = {}
    phones = list(dict.fromkeys(phones))
    if not phones:
        return out
    names = dict(session.execute(select(Buyer.id, Buyer.display_name)).all())

    def keep_the_newest(held: SoldBefore) -> None:
        current = out.get(held.phone)
        if current is None or current.at is None or (held.at is not None and held.at >= current.at):
            out[held.phone] = held

    others = [] if besides_buyer is None else [Sale.buyer_id != besides_buyer]
    for phone, buyer_id, at, sale_id, learned in session.execute(
        select(Sale.account_phone, Sale.buyer_id, Sale.sold_at, Sale.id, Sale.created_at)
        .where(Sale.account_phone.in_(phones), *_a_standing_sale(), *others)
        .order_by(Sale.sold_at, Sale.id)
    ).all():
        buyer = names.get(buyer_id, "a buyer")
        keep_the_newest(SoldBefore(phone, buyer_id, buyer, at, sale_id=sale_id, learned_at=learned))
    if not receipts:
        return out
    waiting = [] if besides_buyer is None else [Offer.buyer_id != besides_buyer]
    for phone, buyer_id, at, offer_id in session.execute(
        select(Offer.account_phone, Offer.buyer_id, Offer.handover_ack_at, Offer.id)
        .where(Offer.account_phone.in_(phones), *_an_open_receipt(), *waiting)
        .order_by(Offer.handover_ack_at, Offer.id)
    ).all():
        buyer = names.get(buyer_id, "a buyer")
        keep_the_newest(SoldBefore(phone, buyer_id, buyer, at, offer_id=offer_id, learned_at=at))
    about_these = BuyerMessage.event_phone.in_(phones)
    word = _newest_words(about_these)
    elsewhere = [] if besides_buyer is None else [word.c.buyer_id != besides_buyer]
    in_the_chats = session.execute(
        select(word.c.phone, word.c.buyer_id, word.c.sent_at, word.c.created_at)
        .where(*_a_receipt_in_the_chat(word), *elsewhere)
        .order_by(word.c.sent_at)
    ).all()
    chats_gone = session.execute(
        select(Offer.account_phone, Offer.buyer_id, Offer.queued_at, Offer.queued_at)
        .where(
            Offer.account_phone.in_(phones),
            *_a_receipt_whose_chat_is_gone(about_these),
            *waiting,
        )
        .order_by(Offer.queued_at, Offer.id)
    ).all()
    for phone, buyer_id, at, learned in (*in_the_chats, *chats_gone):
        buyer = names.get(buyer_id, "a buyer")
        keep_the_newest(
            SoldBefore(phone, buyer_id, buyer, at, in_the_chat=True, learned_at=learned)
        )
    return out


def already_sold_words(buyer_name: str, sale: Sale) -> str:
    """The refusal, the same at the door and on the hand-sale panel."""
    when = f"{sale.verified_at:%d %b %Y}, " if sale.verified_at else ""
    return (
        f"{buyer_name} already bought {sale.account_phone} and paid for it ({when}sale "
        f"#{sale.id}). One number is sold to one buyer once — another buyer may still take it."
    )


def net_cents(session: Session, sale: Sale) -> int:
    """What the sale is worth now: the figure booked first, plus every correction (**B19**)."""
    adjustments = session.scalar(
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0)).where(
            SaleAdjustment.sale_id == sale.id
        )
    )
    return sale.price_cents + int(adjustments or 0)


def net_sql(sale=Sale):
    """:func:`net_cents` as one SQL expression, for any query over ``sales`` — or over ``sale``,
    the name a question gives them when it reads the table twice.

    Summed, it is the money. The Sales page's *net* has always been this arithmetic; most other
    screens summed ``price_cents`` alone, which is the money only while nothing was ever
    corrected — so an operator's correction never reached them, and a credit that differed from
    its receipt reached them only because it overwrote the booked figure (and was then counted
    twice by the screens that did add the corrections). One definition, read by every screen
    that shows money.
    """
    return sale.price_cents + (
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0))
        .where(SaleAdjustment.sale_id == sale.id)
        .correlate(sale)
        .scalar_subquery()
    )


def restate(
    session: Session,
    sale: Sale,
    price_cents: int,
    *,
    price_source: str,
    reason: str,
    created_by: str,
    at: datetime,
) -> int:
    """Bring a sale's net to ``price_cents`` without editing a figure anyone stated (**B19**).

    A stated figure stays where it was and the difference is a signed row, so the history of
    what was booked survives every correction. A sale whose buyer never named a figure has no
    figure to protect: the first one fills the blank rather than "correcting" a zero nobody said.
    Measured against the *net*, not the booked figure, so a correction already on the row is
    counted once — never stacked under the next.

    Returns the adjustment booked, ``0`` for none.
    """
    if sale.price_source == UNSTATED:
        sale.price_cents = price_cents
        sale.price_source = price_source
    delta = price_cents - net_cents(session, sale)
    if delta:
        session.add(
            SaleAdjustment(
                sale_id=sale.id,
                delta_cents=delta,
                reason=reason,
                created_by=created_by[:80],
                created_at=at,
            )
        )
    return delta


def book(
    session: Session,
    *,
    offer: Offer,
    price_cents: int,
    price_source: str,
    quoted_price_cents: int | None,
    raw_price_line: str | None,
    verification_deadline_at: datetime | None,
    country_iso: str | None,
    source: str,
    sold_at: datetime,
    actor: str,
) -> Booked:
    """The sale this offer is going through the door on: its own, the pair's re-opened, or new.

    Raises :class:`AlreadySold` when the pair's row is paid, and :class:`SaleWriteRaced` when
    another writer booked the pair in between — in both cases with nothing written.
    """
    phone = offer.account_phone
    own = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
    if own is not None:
        # A door re-entered after a crash, or a credit the record pass booked against this very
        # offer before its sign-out ran. Either way this offer's sale already stands.
        return Booked(own)

    prior = sale_for_pair(session, offer.buyer_id, phone)
    if prior is None:
        sale = Sale(
            offer_id=offer.id,
            buyer_id=offer.buyer_id,
            account_phone=phone,
            account_country_iso=country_iso,
            price_cents=price_cents,
            quoted_price_cents=quoted_price_cents,
            price_source=price_source,
            raw_price_line=raw_price_line,
            sold_at=sold_at,
            verification_deadline_at=verification_deadline_at,
            source=source,
        )
        session.add(sale)
        _flush(session, phone)
        _read_against_the_list(session, offer, quoted_price_cents, price_cents, country_iso)
        return Booked(sale)

    if prior.verified_at is not None:
        buyer = session.get(Buyer, offer.buyer_id)
        raise AlreadySold(already_sold_words(buyer.display_name if buyer else "The buyer", prior))

    booked = _reopen(
        session,
        prior,
        offer=offer,
        price_cents=price_cents,
        price_source=price_source,
        quoted_price_cents=quoted_price_cents,
        raw_price_line=raw_price_line,
        verification_deadline_at=verification_deadline_at,
        country_iso=country_iso,
        source=source,
        sold_at=sold_at,
        actor=actor,
    )
    _read_against_the_list(session, offer, quoted_price_cents, price_cents, country_iso)
    return booked


def _read_against_the_list(
    session: Session,
    offer: Offer,
    quoted_price_cents: int | None,
    price_cents: int,
    country_iso: str | None,
) -> None:
    """A receipt far under the price listed when the number went is an alert (**D141**).

    Here because every sale a receipt becomes is booked here, once per offer — the run's door
    and the re-opened pair alike — and in the same transaction as the sale. The receipt's own
    figure where it named one, else what is being booked. Nothing about the sale changes.
    """
    from .pricing import receipt_below_list

    receipt = quoted_price_cents if quoted_price_cents is not None else price_cents
    receipt_below_list(session, offer, receipt, country_iso=country_iso)


def _reopen(
    session: Session,
    sale: Sale,
    *,
    offer: Offer,
    price_cents: int,
    price_source: str,
    quoted_price_cents: int | None,
    raw_price_line: str | None,
    verification_deadline_at: datetime | None,
    country_iso: str | None,
    source: str,
    sold_at: datetime,
    actor: str,
) -> Booked:
    """The pair's row, made the record of the sale that stands now.

    What the row *says about the sale* moves to this one — its offer, when it was sold, the
    buyer's clock, the quote, the buyer's sentence, the door it came through — because a row that
    went on describing the refused hand-over would be counted as refused, judged against a
    deadline long past, and shown with a sentence that stopped being true. What it says about
    *money* is corrected by a row (:func:`restate`), never overwritten. The audit line keeps every
    field as it was.
    """
    phone = offer.account_phone
    earlier_offer_id = sale.offer_id
    voided = sale.rejected_at is not None
    was_net = net_cents(session, sale)

    def moment(value: datetime | None) -> str | None:
        return iso_millis(value) if value is not None else None

    before = {
        "offer_id": earlier_offer_id,
        "price_cents": sale.price_cents,
        "net_cents": was_net,
        "price_source": sale.price_source,
        "quoted_price_cents": sale.quoted_price_cents,
        "sold_at": moment(sale.sold_at),
        "verification_deadline_at": moment(sale.verification_deadline_at),
        "rejected_at": moment(sale.rejected_at),
        "blocked_at": moment(sale.blocked_at),
        "source": sale.source,
    }

    sale.offer_id = offer.id
    sale.rejected_at = None
    sale.blocked_at = None
    sale.sold_at = sold_at
    sale.verification_deadline_at = verification_deadline_at
    sale.quoted_price_cents = quoted_price_cents
    sale.raw_price_line = raw_price_line
    sale.source = source
    sale.account_country_iso = country_iso or sale.account_country_iso
    _flush(session, phone)

    earlier = f"offer #{earlier_offer_id}" if earlier_offer_id is not None else "an earlier sale"
    why = "the buyer's refusal of" if voided else "the sign-out that did not happen on"
    delta = restate(
        session,
        sale,
        price_cents,
        price_source=price_source,
        reason=(
            f"re-sold on offer #{offer.id} after {why} {earlier}: "
            f"{format_cents(was_net)} → {format_cents(price_cents)}"
        ),
        created_by=actor,
        at=sold_at,
    )
    audit.record(
        session,
        action="settlement.sale_reopened",
        actor=actor,
        entity_type="sale",
        entity_id=sale.id,
        run_id=offer.run_id,
        before=before,
        after={
            "sale_id": sale.id,
            "offer_id": offer.id,
            "price_cents": price_cents,
            "delta_cents": delta,
            "was": "refused" if voided else "pending",
        },
    )
    return Booked(sale, reopened=True, delta_cents=delta)


def _flush(session: Session, phone: str) -> None:
    """Write, and name a lost race in words rather than as a constraint.

    ``phone`` is passed in, not read off the offer here: a failed flush rolls the session back
    and expires every object in it, so touching the offer in this handler would try to reload
    it through a dead transaction and raise *that* instead.
    """
    try:
        session.flush()
    except IntegrityError as exc:
        raise SaleWriteRaced(
            f"Another sale of {phone} to this buyer was being written at the same moment. "
            "Nothing was written here; ask again and it will be answered from that one."
        ) from exc
