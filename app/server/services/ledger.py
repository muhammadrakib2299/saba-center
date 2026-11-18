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

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.money import format_cents
from ..infra.db import iso_millis
from ..infra.models import Buyer, Offer, Sale, SaleAdjustment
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

    @property
    def words(self) -> str:
        """The reason, naming the buyer and when — read on the row, the preview and the note."""
        when = f" on {self.at:%d %b %Y}" if self.at is not None else ""
        if self.sale_id is not None:
            return f"sold to {self.buyer_name}{when} (sale #{self.sale_id})"
        return f"handed to {self.buyer_name}{when} and not settled (offer #{self.offer_id})"


#: The buyer's own word that it did not keep a number it acknowledged — the verdicts that
#: close an open receipt (`selling.BUYER_DID_NOT_TAKE_IT`, kept here because `selling`
#: imports this module).
_RECEIPT_CLOSED_BY = ("rejected", "duplicate", "country_full", "needs_2fa", "failed")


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
    sale, where there is one, answers for its offer). The newest one names the number.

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
    for phone, buyer_id, at, sale_id in session.execute(
        select(Sale.account_phone, Sale.buyer_id, Sale.sold_at, Sale.id)
        .where(Sale.account_phone.in_(phones), Sale.rejected_at.is_(None), *others)
        .order_by(Sale.sold_at, Sale.id)
    ).all():
        keep_the_newest(
            SoldBefore(phone, buyer_id, names.get(buyer_id, "a buyer"), at, sale_id=sale_id)
        )
    if not receipts:
        return out
    from ..domain.states import OfferState

    waiting = [] if besides_buyer is None else [Offer.buyer_id != besides_buyer]
    for phone, buyer_id, at, offer_id in session.execute(
        select(Offer.account_phone, Offer.buyer_id, Offer.handover_ack_at, Offer.id)
        .where(
            Offer.account_phone.in_(phones),
            Offer.handover_ack_at.is_not(None),
            Offer.dry_run.is_(False),
            Offer.state != OfferState.ABORTED,
            (Offer.verdict.is_(None)) | (Offer.verdict.notin_(_RECEIPT_CLOSED_BY)),
            ~select(Sale.id).where(Sale.offer_id == Offer.id).exists(),
            *waiting,
        )
        .order_by(Offer.handover_ack_at, Offer.id)
    ).all():
        keep_the_newest(
            SoldBefore(phone, buyer_id, names.get(buyer_id, "a buyer"), at, offer_id=offer_id)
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


def net_sql():
    """:func:`net_cents` as one SQL expression, for any query over ``sales``.

    Summed, it is the money. The Sales page's *net* has always been this arithmetic; most other
    screens summed ``price_cents`` alone, which is the money only while nothing was ever
    corrected — so an operator's correction never reached them, and a credit that differed from
    its receipt reached them only because it overwrote the booked figure (and was then counted
    twice by the screens that did add the corrections). One definition, read by every screen
    that shows money.
    """
    return Sale.price_cents + (
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0))
        .where(SaleAdjustment.sale_id == Sale.id)
        .correlate(Sale)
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
