"""Matching what we think we hold against what the buyers say they bought.

This exists because of a finding, not a hunch. On 2026-08-24, seven of the thirty-one
accounts sitting in the vault as fresh inventory had **already been sold** to TG-Lion the
same day, and an eighth had been rejected outright. Nothing reconciled the delivery folder
against the buyer's own confirmations, so a quarter of the stock was a ghost (**N14**).

It also settles a subtler thing. An orphan sidecar is not usually a broken file — it is what
a completed sale leaves behind, because `log_out()` deletes the `.session` and the `.json`
stays (**N15**). Once the ledger knows a phone was sold, quarantine can stop calling that
artefact broken.

Input is a list of buyer messages. In P1 they come from a file the operator exports; from
P2 the seller client reads the same history directly. The parsing is identical either way.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.buyer_messages import BuyerEvent, EventKind, parse_balance, parse_event
from ..domain.phones import resolve_country
from ..domain.states import AccountEventKind, Availability, Liveness, OfferState, Verdict
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    Buyer,
    BuyerBalanceRow,
    BuyerMessage,
    Offer,
    Sale,
)
from . import audit, ledger

log = get_logger("reconcile")

#: ``Offer.source`` for a row this module *reconstructed* from a buyer's own chat, rather
#: than one a run or a hand-sale performed. The distinction is load-bearing outside this
#: file: such an offer records a hand-over somebody already completed, often months ago and
#: often on another machine, so nothing here will ever set ``signed_out`` on it and nothing
#: about it is an action anyone can still take. `notifications` reads this name.
RECONSTRUCTED = "buyer_history"

#: A buyer event maps to a verdict. Nothing here signs anything out: these are records of
#: things that already happened elsewhere.
EVENT_VERDICT: dict[EventKind, Verdict] = {
    EventKind.SOLD: Verdict.SOLD,
    EventKind.REJECTED: Verdict.REJECTED,
    EventKind.BLOCKED: Verdict.BLOCKED,
    EventKind.RECEIVED: Verdict.UNKNOWN,
    # TG GET's "❄️ … is frozen by the company" — a refusal that arrives *before* any
    # receipt, so no price was quoted and the account was never handed over. Same verdict as
    # a rejection, and the same consequence: no sale, no sign-out.
    EventKind.FROZEN: Verdict.REJECTED,
}


@dataclass
class ReconcileReport:
    buyer_key: str
    messages_read: int = 0
    events_parsed: int = 0
    sales_recorded: int = 0
    sales_already_known: int = 0
    sales_verified: list[str] = field(default_factory=list)
    """Pending sales the buyer's confirming message just credited. The operator is waiting
    on exactly these — a TG-Lion country with a wait time is only money once it appears."""
    accounts_marked_sold: list[str] = field(default_factory=list)
    accounts_rejected: list[str] = field(default_factory=list)
    accounts_blocked: list[str] = field(default_factory=list)
    unknown_to_us: list[str] = field(default_factory=list)
    """The buyer paid for a number we have no record of holding. Worth a human look."""
    sales_rebooked: list[str] = field(default_factory=list)
    """Hand sales this pass moved onto the buyer whose own chat proves it received them.
    Money changed sides between two buyers' ledgers, so it is never done quietly."""
    revenue_cents: int = 0
    balance: dict | None = None
    offers_touched: set[int] = field(default_factory=set)
    """Every offer this pass wrote the buyer's word onto, so the runs they belong to can count
    it too (§257). A run's counters used to stop at the moment the run ended, which is before
    TG-LioN has said anything that is money."""

    @property
    def summary(self) -> str:
        rebooked = (
            f" · {len(self.sales_rebooked)} rebooked to the right buyer"
            if self.sales_rebooked
            else ""
        )
        return (
            f"{self.events_parsed} events · {self.sales_recorded} new sales "
            f"(${self.revenue_cents / 100:.2f}) · {len(self.sales_verified)} confirmed "
            f"· {len(self.accounts_marked_sold)} accounts marked sold "
            f"· {len(self.unknown_to_us)} unrecognised{rebooked}"
        )


def _nearest(rows: list, at: datetime | None, moment) -> object | None:
    """The row whose own moment sits closest to ``at``.

    The record is read backwards — ``sync_seller_history`` pages ninety days on the first read
    of a chat — so on the day a buyer is connected the app ingests three months of history in
    one pass, every message arriving *now* and describing *then*. Taking the newest row for a
    ``(buyer, phone)`` pair therefore attached an August credit to a September offer, which is
    how a re-imported number gets sold twice on paper. With no time to go on, the newest is
    still the best answer, and that is the tail of the list.
    """
    if not rows:
        return None
    if at is None:
        return rows[-1]

    def distance(row) -> float:
        stamp = moment(row)
        return abs((stamp - at).total_seconds()) if stamp is not None else float("inf")

    return min(rows, key=distance)


def _find_sale(
    session: Session, buyer_id: int, phone: str, at: datetime | None = None
) -> Sale | None:
    rows = list(
        session.scalars(
            select(Sale)
            .where(Sale.buyer_id == buyer_id, Sale.account_phone == phone)
            .order_by(Sale.id)
        )
    )
    return _nearest(rows, at, lambda row: row.sold_at)


def _find_offer(
    session: Session, buyer_id: int, phone: str, at: datetime | None = None
) -> Offer | None:
    rows = list(
        session.scalars(
            select(Offer)
            .where(Offer.buyer_id == buyer_id, Offer.account_phone == phone)
            .order_by(Offer.id)
        )
    )
    return _nearest(rows, at, lambda row: row.settled_at or row.queued_at)


#: The kinds that prove a buyer **had this number, in this chat**, and so are able to move a
#: hand sale onto it: it asked for the account's login code, acknowledged holding it, credited
#: it, or judged it after signing in.
#:
#: The three left out are the buyer declining to take it — *this country is full*, *already
#: registered*, *send the password* — which say the hand-over stopped rather than happened.
#: Filing a completed sale against a buyer that refused the number would be the same error as
#: the one this repairs, made by the app instead of by a person.
REBOOKING_PROOF = frozenset(
    {
        EventKind.CODE_REQUESTED,
        EventKind.RECEIVED,
        EventKind.SOLD,
        EventKind.BLOCKED,
        EventKind.REJECTED,
        EventKind.FROZEN,
        EventKind.DELETED,
    }
)

#: How much older than the sale a buyer's message may be and still be about it.
#:
#: A hand-over is one sitting: the number goes out, the buyer asks for the code, the receipt
#: lands, and the operator records the sale — minutes apart, in either order. A day is
#: generous for that and nowhere near the case it guards against: a number Telegram refuses
#: leaves the inventory and comes back on the next import (**D41**), so a receipt from weeks
#: earlier is about a copy that has already gone, and moving a live sale onto it would be
#: this module inventing history.
REBOOK_LEEWAY = timedelta(days=1)


def _mistaken_hand_sale(
    session: Session, buyer: Buyer, event: BuyerEvent, when: datetime | None
) -> Sale | None:
    """An open hand sale filed under a buyer that has no record of this number.

    The operator sold `+584244951134` by hand and picked **NewOne** in the drawer's buyer list
    by mistake. It went to **TG-LioN**, whose own chat holds all three messages of the
    hand-over. Every lookup here is scoped to the buyer *our row names* — `_find_sale(buyer.id,
    …)`, `_find_offer(buyer.id, …)` — so TG-LioN's receipt could not reach a sale filed under
    NewOne, and this module did what it does for a number it has never seen: it wrote a
    **second** offer. The books ended up holding one sale naming a buyer with no record of the
    number and one offer naming the buyer that has all of it.

    Every one of these has to hold, because moving a sale moves money between two buyers'
    ledgers:

    * **the message in hand proves possession** — the buyer asked for the account's code,
      acknowledged holding it, credited it, or judged it after signing in
      (:data:`REBOOKING_PROOF`) — and it is **not from long before the sale**
      (:data:`REBOOK_LEEWAY`).
    * **this buyer has no sale for the number already.** `sales` is unique on (buyer, phone),
      and a buyer that already holds the number on its own books settles the question.
    * **exactly one open hand sale is a candidate.** Two, under two buyers, is a number that
      appears to have been sold twice — not a dropdown mistake.
    * **recorded by hand**, on the sale and on its offer. An automated run offers to the buyer
      it ran against — there is no field for the operator to get wrong — so a sale the app made
      itself is never re-filed, whatever some other buyer's chat happens to mention.
    * **still open** — no credit read, no refusal — **or marked paid, when the message in
      hand is this buyer's credit** (review **P5**). *A verified sale is no longer a typo* was
      the rule, and it left a verified one alone — but nothing else was done about it either:
      this buyer's credit then found no sale under its own name and booked a second one, so
      one hand-over was two paid sales. A sale that passes every other rule here can only have
      been marked paid **by hand** (*Mark paid*): a buyer that had credited it would have
      mentioned the number, which the last rule below already refuses. So what a person
      asserted gives way to what a buyer said — and only to money: a receipt, a code request
      or a refusal from another buyer does not move a paid sale.
    * **the named buyer has never mentioned the number**, in its own chat or on any other
      offer. Two buyers both naming one number is the shape of a number offered twice, and
      picking one of them on a rule would be inventing an answer the record does not settle.
    """
    if event.kind not in REBOOKING_PROOF:
        return None
    phone = event.phone
    if when is None:
        when = utcnow()
    # This buyer already having a sale for the number settles it: there is nothing mis-filed,
    # and `sales` is unique on (buyer, phone), so moving a second one here would not even be
    # writable. Asked first because it is the cheapest way to say "nothing to do".
    if _find_sale(session, buyer.id, phone) is not None:
        return None
    still_open = [Sale.rejected_at.is_(None)]
    if event.kind is not EventKind.SOLD:
        # Only this buyer's credit moves a sale somebody marked paid (review P5).
        still_open.append(Sale.verified_at.is_(None))
    candidates = session.scalars(
        select(Sale)
        .where(
            Sale.account_phone == phone,
            Sale.buyer_id != buyer.id,
            Sale.source == "manual",
            *still_open,
        )
        .order_by(Sale.id)
        .limit(2)
    ).all()
    # Two open hand sales for one number, under two buyers, is not a dropdown mistake — it is
    # a number that appears to have been sold twice, and choosing between them on a rule would
    # be inventing the answer this whole function refuses to invent.
    if len(candidates) != 1:
        return None
    sale = candidates[0]
    if when < sale.sold_at - REBOOK_LEEWAY:
        return None
    # The offer has to agree that this was a hand sale. `Sale.source` and `Offer.source` are
    # written together and a row where they disagree is one this pass should not be reasoning
    # about at all.
    offer = session.get(Offer, sale.offer_id) if sale.offer_id is not None else None
    if offer is None or offer.source != "manual":
        return None
    # Does the buyer on the row know this number at all? Its own chat is the record —
    # `buyer_messages.event_phone` is stamped at storage time — and the books are the other
    # half: any offer for that pair but this one means the number was genuinely put to it.
    named = session.scalar(
        select(func.count(BuyerMessage.id)).where(
            BuyerMessage.buyer_id == sale.buyer_id, BuyerMessage.event_phone == phone
        )
    )
    if named:
        return None
    others = session.scalar(
        select(func.count(Offer.id)).where(
            Offer.buyer_id == sale.buyer_id, Offer.account_phone == phone, Offer.id != offer.id
        )
    )
    return None if others else sale


def _rebook(
    session: Session,
    sale: Sale,
    buyer: Buyer,
    event: BuyerEvent,
    report: ReconcileReport,
    *,
    actor: str,
) -> tuple[Sale, Offer]:
    """Move one hand sale, and the offer under it, onto the buyer that actually received it.

    **The price the operator typed is left alone.** $1.20 was booked against a buyer that
    turned out not to be the buyer, and rewriting it here would be this module deciding what a
    sale is worth from a receipt. The credit settles it through a `SaleAdjustment` (**B19**),
    which is where every other price disagreement in this application is recorded.

    **The quote moves.** A quote is a claim about what *this* buyer advertises; the one on the
    row was read off the wrong buyer's price list, and leaving it there would have the Sales
    page compare TG-LioN's payment against a number TG-LioN never published — the one
    comparison `quoted_price_cents` exists to make.
    """
    offer = session.get(Offer, sale.offer_id)
    assert offer is not None  # guaranteed by `_mistaken_hand_sale`
    was = session.get(Buyer, sale.buyer_id)
    sale.buyer_id = offer.buyer_id = buyer.id
    # The wrong buyer's advertised rate, cleared rather than kept. `event.price_cents` is set
    # when the message in hand is the receipt; when it is the code request that arrives first,
    # the receipt behind it fills both in through the RECEIVED branch below.
    sale.quoted_price_cents = offer.quoted_price_cents = event.price_cents
    # A hand-over the buyer never had a record of leaves a reconstructed offer behind — this
    # bug's own footprint, written by the branch below on an earlier pass: same number, same
    # minute, right buyer, and no sale on it. One hand-over is one offer, so it is folded here
    # rather than left for the Buyers page to count as a second sale that never happened.
    for stray in session.scalars(
        select(Offer).where(
            Offer.buyer_id == buyer.id,
            Offer.account_phone == sale.account_phone,
            Offer.source == RECONSTRUCTED,
            Offer.id != offer.id,
        )
    ):
        if session.scalar(select(func.count(Sale.id)).where(Sale.offer_id == stray.id)):
            continue
        if session.scalar(select(func.count(Account.id)).where(Account.sold_offer_id == stray.id)):
            continue
        offer.seller_account_id = offer.seller_account_id or stray.seller_account_id
        session.delete(stray)
    report.sales_rebooked.append(sale.account_phone)
    audit.record(
        session,
        action="sale.buyer_corrected",
        actor=actor,
        entity_type="sale",
        entity_id=sale.id,
        after={
            "phone": sale.account_phone,
            "from": was.key if was is not None else None,
            "to": buyer.key,
            "offer_id": offer.id,
            "said": event.raw.strip()[:200],
        },
    )
    log.info(
        "reconcile.sale_rebooked",
        phone=sale.account_phone,
        to=buyer.key,
        sale_id=sale.id,
    )
    return sale, offer


def _stock_postdates(account, when: datetime | None) -> bool:
    """True when this copy of the number arrived *after* the message was written.

    A number Telegram refuses leaves the inventory and comes back on the next import (D41), so
    one phone can be several accounts over time. A ninety-day-old *Congrats* is about a copy
    that has already gone, and must not take the fresh one off the shelf.
    """
    imported = getattr(account, "imported_at", None)
    return bool(imported is not None and when is not None and imported > when)


def record_balance(
    session: Session,
    buyer: Buyer,
    text: str,
    *,
    source: str,
    seller_account_id: int | None = None,
) -> dict | None:
    """Mirror a buyer's account page — TG GET's ``/account``, TG-Lion's ``/settings`` — tagged
    with the connected account it was read through.

    A buyer keeps a separate account per operator Telegram, so the same buyer answers with a
    different id and balance depending on who asks; ``seller_account_id`` is what lets the Buyers
    card show the account the operator selected. Returns the mirrored figures, or ``None`` when
    the text carried no balance. The buyer's word, never authoritative for our ledger (**D24**).
    """
    parsed = parse_balance(text)
    if parsed is None or parsed.balance_cents is None:
        return None
    session.add(
        BuyerBalanceRow(
            buyer_id=buyer.id,
            seller_account_id=seller_account_id,
            account_id=parsed.account_id,
            balance_cents=parsed.balance_cents,
            sold_count=parsed.sold_count,
            unverified_count=parsed.unverified_count,
            rank=parsed.rank,
            source=source,
            raw=parsed.raw[:2000],
        )
    )
    return {
        "account_id": parsed.account_id,
        "balance_cents": parsed.balance_cents,
        "sold_count": parsed.sold_count,
        "unverified_count": parsed.unverified_count,
        "rank": parsed.rank,
    }


#: A message with the moment it was sent, and the labels of any inline buttons it carried.
#: A bare string is "now" and no buttons — the paste path, where the operator is reading the
#: buyer's chat as it stands. The record supplies real timestamps, and BOT - STAR's price,
#: which is on a button and nowhere else (SESSION §189).
Dated = str | tuple[str, datetime | None] | tuple[str, datetime | None, Sequence[str] | None]


def ingest(
    session: Session,
    buyer: Buyer,
    messages: list[Dated],
    *,
    source: str = RECONSTRUCTED,
    actor: str = "operator",
    seller_account_id: int | None = None,
) -> ReconcileReport:
    """Read a buyer's messages and make our books agree with them.

    Idempotent: re-running over the same messages records nothing twice, because a sale is
    keyed on (buyer, phone).

    A message may carry the time it was sent. A credit that landed at 11:02 verifies the sale
    *at 11:02*, and a sale we never recorded is booked on the day the buyer paid — not on the
    day somebody got round to reading the record.
    """
    dated: list[tuple[str, datetime | None, tuple[str, ...]]] = []
    for item in messages:
        if isinstance(item, str):
            dated.append((item, None, ()))
        elif len(item) == 2:
            dated.append((item[0], item[1], ()))
        else:
            dated.append((item[0], item[1], tuple(item[2] or ())))
    report = ReconcileReport(buyer_key=buyer.key, messages_read=len(dated))

    for text, _at, _buttons in dated:
        mirrored = record_balance(
            session, buyer, text, source=source, seller_account_id=seller_account_id
        )
        if mirrored is not None:
            report.balance = mirrored

    events = [
        (event, at)
        for text, at, buttons in dated
        if (event := parse_event(text, buttons)) is not None
    ]
    report.events_parsed = len(events)

    for event, at in events:
        if not event.phone:
            continue
        _apply(
            session,
            buyer,
            event,
            report,
            source=source,
            actor=actor,
            at=at,
            seller_account_id=seller_account_id,
        )

    # The run that offered a number hears what the buyer said about it, however late (§257):
    # the credit eighteen hours after TG-LioN's receipt, a refusal after the sign-out. Once per
    # pass and per run, after every event is on its offer, so a burst of ten credits for one
    # run is one recount rather than ten.
    from . import selling

    selling.follow_late_verdicts(session, report.offers_touched)

    audit.record(
        session,
        action="reconcile.ingest",
        actor=actor,
        entity_type="buyer",
        entity_id=buyer.key,
        after={
            "messages": report.messages_read,
            "events": report.events_parsed,
            "new_sales": report.sales_recorded,
            "revenue_cents": report.revenue_cents,
            "marked_sold": report.accounts_marked_sold,
        },
    )
    log.info("reconcile.done", buyer=buyer.key, summary=report.summary)
    return report


def _finalize_sale(
    session: Session,
    sale: Sale,
    offer: Offer,
    event: BuyerEvent,
    *,
    source: str,
    at: datetime | None = None,
) -> bool:
    """Finalise a recorded sale from the buyer's confirming message.

    TG-Lion's ``Congrats +phone Add $X`` is the money-credited event for a country that
    waited (Fiji: 18 hrs). A sale we already hold therefore flips from *pending* to
    *verified* here — at the moment the buyer said so, when the message carries one — and if
    the credited amount differs from what the sale is worth, the difference is written as a
    SaleAdjustment (B19: corrections are new rows, history stays truthful).

    *Only* as a row. This also overwrote ``price_cents`` with the credit, and every screen that
    honours B19 adds the rows to the price — so a receipt of 0.45 credited at 0.50 read 0.55 on
    the Sales page and the Dashboard, the difference counted twice. ``ledger.restate`` measures
    against the *net*, so a correction the operator already made is not stacked under this one,
    and fills a figure the buyer never named rather than "correcting" a zero nobody said.
    """
    now = at or utcnow()
    was_pending = sale.verified_at is None
    sale.verified_at = sale.verified_at or now
    # A credited sale is no longer blocked on our sign-out, whatever the buyer said before it
    # paid; and the offer's verdict, which may have read BLOCKED in between, is now SOLD.
    sale.blocked_at = None
    offer.verdict = Verdict.SOLD
    # …and no longer refused (the audit of 2026-11-18). A credit is the buyer's last word on
    # the money: `refusals.apply` will not void a sale already credited, and a refusal read
    # *before* the credit is overruled by it the same way. Left standing, the row read verified
    # **and** refused — counted in both tiles on the Sales page, and left out of every money
    # figure on the Dashboard, which drops refused sales. Only `ledger._reopen` cleared it.
    if sale.rejected_at is not None:
        refused_at, sale.rejected_at = sale.rejected_at, None
        audit.record(
            session,
            action="sale.refusal_overruled_by_credit",
            actor=source,
            entity_type="sale",
            entity_id=sale.id,
            before={"rejected_at": refused_at.isoformat()},
            after={"verified_at": sale.verified_at.isoformat(), "said": event.raw.strip()[:200]},
        )
    # The credit **replaces** the receipt, rather than only filling a blank.
    #
    # `raw_price_line` is what the *Buyer said* column reads, and that column asks what the
    # buyer's word about this number is now. A receipt is a promise — *Account received, sell
    # price 0.90, wait 18 hrs* — and the credit is the answer to it. Kept as a fill-a-blank,
    # a sale would go on saying *account received* for ever after the money landed, which is
    # the operator's own complaint about this column said the other way round. Nothing is
    # lost: the receipt stays in the transcript and in the buyer's own chat.
    sale.raw_price_line = event.raw[:500] or sale.raw_price_line

    credited = event.price_cents
    if credited is not None and (
        credited != ledger.net_cents(session, sale) or sale.price_source == ledger.UNSTATED
    ):
        ledger.restate(
            session,
            sale,
            credited,
            price_source="bot_field",
            reason=f"credited by {source}: {event.raw.strip()[:200]}",
            created_by=source,
            at=now,
        )
        # The offer quoted this sale; leave it agreeing with what the buyer paid, or the Sell
        # screen and the ledger show two different numbers for one hand-off.
        offer.price_cents = credited
    return was_pending


#: Offer states a buyer's later message may still move. A settled, aborted or flagged offer
#: is history; the record replays our own runs' receipts and code requests back at us, and
#: those must not walk a finished offer backwards (a `settled` row read as `awaiting_reply`
#: becomes a false alarm at the next restart).
_IN_FLIGHT = frozenset(
    {
        OfferState.QUEUED,
        OfferState.PRECHECK,
        OfferState.DIALING,
        OfferState.OFFERED,
        OfferState.AWAITING_REPLY,
        OfferState.REPLIED,
    }
)


def _apply(
    session: Session,
    buyer: Buyer,
    event: BuyerEvent,
    report: ReconcileReport,
    *,
    source: str,
    actor: str,
    at: datetime | None = None,
    seller_account_id: int | None = None,
) -> None:
    """Record one buyer event against our books.

    ``seller_account_id`` is *whose* history this came from, and it matters more than it
    looks. A reconstructed offer used to be written without it, so every sale rebuilt from a
    buyer's own messages was anonymous: the app knew which connected account it had read (it
    stamps the message and the balance with it) and then dropped the fact one call later.

    The cost shows up the day an operator swaps Telegram accounts. The old account's sales
    stay on the books — deliberately, `sellers.delete_account` says so: *"a run or an offer
    is the ledger's fact"* — but nothing could tell them apart from the new account's, so the
    Buyers page reported 263 sales against a buyer whose own books said 31, and both numbers
    were right about different accounts. With this recorded, the two populations are separable
    for good.
    """
    when = at or utcnow()
    account = session.scalar(
        select(Account).where(Account.phone == event.phone, Account.deleted_at.is_(None))
    )
    if account is None and event.kind is EventKind.SOLD:
        report.unknown_to_us.append(event.phone)

    # Before anything is looked up under *our* buyer: is there a hand sale for this number
    # filed under a buyer that has no record of it? Then the operator picked the wrong name in
    # the drawer, this buyer's own message is the proof, and the sale moves here rather than a
    # second offer being written beside it.
    sale = offer = None
    mistaken = _mistaken_hand_sale(session, buyer, event, when)
    if mistaken is not None:
        sale, offer = _rebook(session, mistaken, buyer, event, report, actor=actor)

    offer = offer or _find_offer(session, buyer.id, event.phone, when)
    if offer is None:
        offer = Offer(
            account_id=account.id if account else None,
            account_phone=event.phone,
            buyer_id=buyer.id,
            seller_account_id=seller_account_id,
            state=OfferState.SETTLED,
            dry_run=False,
            source=source,
            queued_at=when,
            settled_at=when,
        )
        session.add(offer)
        session.flush()
    elif account is not None and offer.account_id is None:
        offer.account_id = account.id

    # Never overwrite: an offer made by a live run already knows whose account sent it, and
    # that is the better fact than whoever happened to read the buyer's history afterwards.
    if offer.seller_account_id is None and seller_account_id is not None:
        offer.seller_account_id = seller_account_id
    report.offers_touched.add(offer.id)

    # The sale this event is about, if we already recorded one. The buyer's later messages —
    # the receipt's window, a "wait 24 hours" block, the credit — all land on this same row,
    # which is what the Sales page reads. Reconciliation used to update the *offer* and leave
    # the sale untouched, so the Window column never moved after the sale was first booked.
    sale = sale or _find_sale(session, buyer.id, event.phone, when)

    if event.kind is EventKind.RECEIVED:
        offer.quoted_price_cents = offer.quoted_price_cents or event.price_cents
        # …and the sale's, when it has none. A rebooked sale arrives here with its quote
        # cleared — it belonged to a buyer that was never party to the sale — and this
        # receipt is the new buyer's own figure for this number. Only ever fills a blank.
        if sale is not None and sale.quoted_price_cents is None:
            sale.quoted_price_cents = event.price_cents
        # The receipt is also the first thing the buyer *said* about this number, and until
        # the credit arrives it is the only thing. A sale with nothing here reads **nothing
        # recorded** in the *Buyer said* column while the sentence sits in the buyer's chat —
        # which is what the operator found on a hand sale they had entered without a note.
        # Only a blank: a credit already read is the later and better word.
        if sale is not None and not sale.raw_price_line:
            sale.raw_price_line = event.raw[:500]
        if event.verification_seconds:
            # The receipt states how long the buyer holds the account before crediting
            # (TG GET's verification window; TG-Lion's per-country "wait time: 18 hrs").
            # The deadline is that far *ahead* of the receipt — booking it as `now` would
            # make every waiting sale look overdue the instant it was received.
            offer.verification_deadline_at = when + timedelta(seconds=event.verification_seconds)
            # …and the sale's deadline moves with it, anchored to the sale rather than to now
            # so a receipt read a day after the sale does not push the window a day out.
            if sale is not None and sale.verified_at is None:
                sale.verification_deadline_at = sale.sold_at + timedelta(
                    seconds=event.verification_seconds
                )
        # Not `AWAITING_REPLY`: nothing of ours is in flight. Startup recovery turns every
        # awaiting-reply offer into `needs_attention` ("run.interrupted_awaiting_reply"), so
        # every reconcile used to manufacture a fresh crop of false alarms at the next boot.
        # And only an offer that is still open moves at all — a settled one is history.
        if offer.state in _IN_FLIGHT:
            offer.state = OfferState.CLASSIFIED
        return

    # A progress signal, not an outcome: the buyer has started signing in and wants the
    # login code. It says nothing about whether the sale completed, so it must not reach the
    # verdict below — and least of all fall through to the sold branch. From the record it
    # is always stale (the run that asked has long finished), so it moves nothing there.
    if event.kind is EventKind.CODE_REQUESTED:
        if source != RECONSTRUCTED and offer.state in _IN_FLIGHT:
            offer.state = OfferState.AWAITING_REPLY
        return

    # `.get`, not `[...]`. Every branch below returns except the last, so an unmapped kind
    # fell through to **sold** and wrote a Sale row for a message nobody had classified.
    # Failing closed on UNKNOWN is the only safe direction for a value that reaches money.
    offer.verdict = EVENT_VERDICT.get(event.kind, Verdict.UNKNOWN)
    offer.error_detail = event.detail or None

    if event.kind is EventKind.BLOCKED:
        # The buyer found a live session on the number and restarted its clock — "Please wait
        # 24 hours". Which session is a fact the offer already holds: if `signed_out` is set,
        # ours went seconds after the receipt and the one the buyer means is another device's
        # (D46, D57), and the buyer will look again once its own session is a day old. Only an
        # offer that never signed out is still owed the sign-out.
        report.accounts_blocked.append(event.phone)
        if not offer.signed_out:
            offer.sign_out_required = True
        if sale is not None and sale.verified_at is None:
            sale.blocked_at = when
            if event.verification_seconds:
                sale.verification_deadline_at = when + timedelta(seconds=event.verification_seconds)
        return

    # A deletion is a refusal the buyer found by signing in, so it lands here rather than in a
    # branch of its own: the sale is void and the offer is closed on the buyer's word, exactly
    # as a freeze is. Where it *differs* — the number is gone for good rather than frozen — is
    # a question about the account, and `outcomes` already answers it; `refusals.apply` leaves
    # the account alone for anything but a spam refusal (**D62**), which this does not change.
    if event.kind in (EventKind.REJECTED, EventKind.FROZEN, EventKind.DELETED):
        report.accounts_rejected.append(event.phone)
        # The sale, the offer and — after a hand-over — the account, in one place, so this
        # pass and the run's own read-back cannot disagree about what a refusal means (**D62**).
        # The sale part is the §101 fix: a refused sale is `rejected_at`, never *pending*.
        from . import refusals

        refusals.apply(
            session,
            buyer_name=buyer.display_name,
            offer=offer,
            event=event,
            sale=sale,
            actor=actor,
            when=when,
        )
        return

    if event.kind is not EventKind.SOLD:
        # Not a refusal, not a receipt, and not money. Record it and stop rather than
        # guessing — the branch below creates a Sale, and nothing should arrive there by
        # default.
        return

    # --- sold -------------------------------------------------------------
    if sale is not None:
        report.sales_already_known += 1
        # A pending sale (e.g. a TG-Lion country with a wait time) is *finalised* the
        # moment the buyer's confirming message arrives: mark it verified and, if the
        # credited amount differs from what we recorded, keep the difference as a
        # truthful SaleAdjustment (B19) rather than silently rewriting history.
        if _finalize_sale(session, sale, offer, event, source=source, at=when):
            report.sales_verified.append(event.phone)
    else:
        # "Nothing was said" and "nothing was paid" are different facts, and this used to
        # write both as 0.
        #
        # TG GET and TG-Lion put the amount in the credit itself ("… and 0.70$ has been
        # added"). BOT - STAR does not: its confirmation is "🎉 Congratulations, number
        # +66820937389 confirmed" and the offer was only ever on an inline button — which is
        # not message text, so it is not in the record at all. Booking those at zero would
        # have added 140 sales worth $0.00 to this machine's books, understating the money
        # and pulling the average sale from $0.72 to $0.55 for no reason but a parser's
        # silence.
        #
        # The price is not guessed from the price list either: a quote today is not what a
        # buyer paid three weeks ago, and this file's whole purpose is to make the books
        # agree with what the buyer actually said.
        if event.price_cents is not None:
            price, price_source = event.price_cents, "bot_field"
        elif offer.quoted_price_cents:
            # The buyer quoted *this number* on the inline button of its own receipt, and its
            # credit names no figure. That quote is what the number fetched, and it is the
            # buyer's own word about its own purchase — not an inference. Booking zero here
            # is what left 144 BOT - STAR sales reading $0.00 (SESSION §188).
            #
            # Still never the price list: a quote published today is not what was paid three
            # weeks ago, and this file exists to make the books agree with what the buyer
            # actually said, about this number, at the time.
            price, price_source = offer.quoted_price_cents, "button"
        else:
            price, price_source = 0, "unstated"
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=event.phone,
                # The number is the country, and it is here whether the account is or not.
                #
                # A sale reconstructed from a buyer's own credit message names an account
                # this machine may never have held — `account` is then None and this was
                # simply NULL, which is how 456 sales came to read *Unknown · no country* on
                # the Sales page while their numbers said Greece, Ukraine and Swaziland in
                # plain sight. The Inventory column has always been documented as "resolved
                # from the number itself; the sidecar is only a fallback"; this is the same
                # rule, applied where there is no sidecar to fall back to.
                #
                # `resolve_country` returns None rather than guessing when E.164 cannot place
                # the number, so an unresolvable one still reads *Unknown* honestly.
                account_country_iso=(account.country_iso if account else None)
                or resolve_country(event.phone).iso,
                price_cents=price,
                quoted_price_cents=offer.quoted_price_cents,
                price_source=price_source,
                raw_price_line=event.raw[:500],
                sold_at=when,
                verified_at=when,
                source=source,
            )
        )
        offer.price_cents = price
        offer.price_source = price_source
        report.sales_recorded += 1
        report.revenue_cents += price

    if (
        account is not None
        and account.availability is not Availability.SOLD
        and not _stock_postdates(account, when)
    ):
        previous = account.availability
        account.availability = Availability.SOLD
        account.liveness = Liveness.DEAD
        account.sold_offer_id = offer.id
        # Sold is terminal, so it must carry no leftover reason for having been *parked*: a
        # buyer can pay for a number that was sitting in `2FA Waiting` (a reset that completed,
        # or a hand sale off the tab), and this is the one door to `sold` that reached it while
        # still `quarantined·waiting·twofa_reset`. Left set, `waiting_kind`/`waiting_until`/
        # `disposition` made a sold row read as parked stock and drew a queued reset that then
        # died "A sold account is not ours to touch" (the settlement and manual-sale doors clear
        # `disposition`/`held_reason` for the same reason; they never reach a waiting row, so
        # they did not need the two dates — this door does).
        account.disposition = None
        account.held_reason = None
        account.waiting_until = None
        account.waiting_kind = None
        account.updated_at = utcnow()
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.SOLD,
            from_state=previous.value,
            to_state=Availability.SOLD.value,
            actor=actor,
            detail={"buyer": buyer.key, "price_cents": offer.price_cents, "source": source},
        )
        report.accounts_marked_sold.append(event.phone)


# ------------------------------------------------------------- from the record

#: What a buyer's own messages have been telling us, kept by the six-hourly history sync and
#: read from here. Only the kinds that move a sale or an account; a `/account` mirror is a
#: balance, not an event about a number.
#:
#: ``deleted`` joined the other five on 2026-09-10. It had been in the parser and in
#: :mod:`outcomes` since TG-Lion's three per-number verdicts were read together, and in neither
#: of these two places — so a deletion was parsed, stored, and then moved nothing at all:
#: `+584146320674` sold for $0.90 on 08 September was still *pending, overdue 27h* while
#: ``🔴 Deleted +584146320674 No Add`` sat on the record. It belongs here for the same reason
#: ``frozen`` does: TG-Lion signs into everything it was handed and reports one verdict per
#: number, so a deletion arrives *after* the hand-over. The buyer had the account, and nothing
#: is coming.
_RECORD_KINDS = ("sold", "received", "rejected", "blocked", "frozen", "deleted")


def earned_here() -> object:
    """A condition selecting the sales earned through an account this app still holds.

    "Still holds" rather than "ever held" is the whole point. `sellers.delete_account` keeps a
    deleted account's sales on purpose — they are the ledger's fact — so the books outlive the
    account, and after a swap they describe somebody the operator is no longer. This is what
    lets a page show the two populations apart instead of adding them up.

    An unattributed sale (``seller_account_id IS NULL``) is deliberately **not** counted here.
    It means *"not traceable to an account this app still holds"*, which is either a sale from
    a deleted account or one whose originating messages went with it. Either way it is not
    this account's, and claiming it would be the same error in the other direction.
    """
    from ..infra.models import SellerAccount

    return Sale.offer_id.in_(
        select(Offer.id).where(Offer.seller_account_id.in_(select(SellerAccount.id)))
    )


def earned_by(phone: str) -> object:
    """A condition selecting the sales earned through **one** connected account.

    :func:`earned_here` asks *"was this sold through any account the app still holds"*, which
    is the right question for a ledger that has to keep a deleted account's takings apart from
    a current one's. This asks the narrower one the operator asks once they have named a
    default: *whose*.

    Same deliberate exclusion of `seller_account_id IS NULL`, and for the same reason — an
    unattributed sale is not this account's, and claiming it for whichever account happens to
    be selected would be exactly the inference this ledger refuses to make.
    """
    from ..infra.models import SellerAccount

    return Sale.offer_id.in_(
        select(Offer.id).where(
            Offer.seller_account_id.in_(
                select(SellerAccount.id).where(SellerAccount.phone == phone)
            )
        )
    )


def earned_by_nobody() -> object:
    """A condition selecting the sales traceable to **no** account — the offer names none.

    The third population, and the one the two above deliberately leave out: a sale
    reconstructed from a deleted account's chat, or a hand sale the operator typed in with no
    observed seller. The Sales page offers it as its own choice — *not traceable to an account*
    — because the count of it is the honest answer to "where did the rest go".
    """
    return Sale.offer_id.in_(select(Offer.id).where(Offer.seller_account_id.is_(None)))


def unreconciled(session: Session, buyer: Buyer) -> int:
    """How many of this buyer's messages are still waiting to be applied to the books."""
    return int(
        session.scalar(
            select(func.count(BuyerMessage.id)).where(
                BuyerMessage.buyer_id == buyer.id,
                BuyerMessage.outgoing.is_(False),
                BuyerMessage.reconciled_at.is_(None),
                BuyerMessage.event_kind.in_(_RECORD_KINDS),
            )
        )
        or 0
    )


def reread_unparsed(session: Session, buyer: Buyer) -> int:
    """Give the parser as it stands **today** another look at what it could not read before.

    `event_kind` is stamped once, by `buyer_history._annotate`, at the moment a message is
    stored — and :func:`reconcile_from_record` selects on it. So a sentence the parser learns
    afterwards never reaches a message already on record: the row keeps its `NULL` and is
    invisible to the books for ever.

    That is not a hypothetical. It has been corrected by hand three times — migrations
    `a2c5e81b4d90`, `e9c4d7f21a58` and `d6a2f04b8e15`, whose own docstring says *"nothing has
    ever re-derived it"* — and each correction held only until the next pattern landed. The
    fourth occurrence was found by the operator on the running app: `+584146320674`, sold to
    TG-Lion for $0.90, reading *pending · overdue 27h 53m* while ``🔴 Deleted +584146320674 No
    Add`` had been sitting in the record since the morning of the 9th. The pattern for that
    sentence shipped after the message was stored, so nothing was ever going to look at it
    again. A one-off sweep would have fixed that number and left the fifth occurrence to be
    found the same way — by a person, reading a screen, wondering why the money had not come.

    So the sweep runs on every pass instead. It is the same rule migration `d6a2f04b8e15`
    settled, and for its reason: **only ever fill a blank.** A pattern that is later narrowed
    must never erase a kind a message already has, because that would hide a real sale from
    reconciliation — the exact failure this area exists to prevent. A stored kind that is
    *wrong* is a different problem and wants a person, not a sweep.

    The cost is re-reading the blanks that will never parse — price lists, mostly, which is
    what the great majority of them are. Measured on the operator's own record: **692 blanks,
    188 ms for TG-Lion's 435 and about 320 ms for all four buyers**, paid by a job that runs
    six-hourly and after each history sync. Cheap enough to prefer over another migration,
    which is the alternative it replaces.

    What that figure does *not* do is stay still: the blank set is every message the parser
    cannot read, it only shrinks when a pattern is added, and the record grows by ninety days
    per connected account. If it ever stops being cheap the answer is to stamp the parser's own
    fingerprint on the row and sweep only what is behind it — more moving parts, and not worth
    them at 320 ms.
    """
    rows = session.scalars(
        select(BuyerMessage).where(
            BuyerMessage.buyer_id == buyer.id,
            BuyerMessage.outgoing.is_(False),
            BuyerMessage.event_kind.is_(None),
            # A message already applied is not re-read even if it gains a kind: `reconciled_at`
            # is the record of our having acted, and re-opening it would double-count.
            BuyerMessage.reconciled_at.is_(None),
            BuyerMessage.text.is_not(None),
            BuyerMessage.text != "",
        )
    ).all()
    if not rows:
        return 0

    # The same function that stamped the row in the first place, so the sweep and the store
    # path cannot drift apart — as the migrations that came before this also did.
    from .buyer_history import _annotate

    filled = 0
    for row in rows:
        kind, phone, cents = _annotate(row.text or "", row.buttons or ())
        if kind is None:
            continue
        row.event_kind, row.event_phone, row.price_cents = kind, phone, cents
        filled += 1
    if filled:
        session.flush()
        log.info("reconcile.reread", buyer=buyer.key, looked_at=len(rows), filled=filled)
    return filled


def reopen_mistaken_hand_sales(session: Session, buyer: Buyer) -> int:
    """Unapply this buyer's messages about a number whose hand sale names somebody else.

    The correction in :func:`_mistaken_hand_sale` fires while a message is being applied, and
    a message is applied **once**: `reconciled_at` is the record of our having acted. The
    hand-over that found this had already been read six hours before the fix existed — TG-LioN's
    receipt for `+584244951134` was ingested, wrote a second offer, and was stamped. Left at
    that, the fix would repair every mistake but the one the operator is looking at.

    So the messages that prove it go back to unread, and the ordinary pass below applies them
    again through the one implementation rather than a second one written to reach old rows.
    ``ingest`` is idempotent — a receipt read twice costs a ``sales_already_known`` — and the
    candidate disappears the moment the sale moves, so this settles rather than cycling.

    Deliberately narrow: only messages naming a number that has an open hand sale filed under a
    different buyer, and only where all of :func:`_mistaken_hand_sale`'s conditions already
    hold. On books with no such sale it is one query that matches nothing.
    """
    # The numbers at issue: an open hand sale, filed under some buyer, that this buyer's record
    # names anyway. The narrow join first, so the per-row checks below run on a handful.
    phones = session.scalars(
        select(Sale.account_phone)
        .where(
            Sale.source == "manual",
            Sale.buyer_id != buyer.id,
            Sale.verified_at.is_(None),
            Sale.rejected_at.is_(None),
            Sale.account_phone.in_(
                select(BuyerMessage.event_phone).where(
                    BuyerMessage.buyer_id == buyer.id,
                    BuyerMessage.outgoing.is_(False),
                    BuyerMessage.reconciled_at.is_not(None),
                    BuyerMessage.event_kind.in_([str(kind) for kind in REBOOKING_PROOF]),
                )
            ),
        )
        .distinct()
    ).all()
    reopened = 0
    for phone in phones:
        rows = session.scalars(
            select(BuyerMessage).where(
                BuyerMessage.buyer_id == buyer.id,
                BuyerMessage.outgoing.is_(False),
                BuyerMessage.event_phone == phone,
                BuyerMessage.reconciled_at.is_not(None),
                BuyerMessage.event_kind.in_(_RECORD_KINDS),
            )
        ).all()
        # Every one of the four conditions, asked of the earliest message that could move it —
        # the same question the pass itself will ask when the row comes round again.
        if not rows or not any(
            _mistaken_hand_sale(session, buyer, event, row.sent_at) is not None
            for row in rows
            if (event := parse_event(row.text or "", row.buttons or ())) is not None
        ):
            continue
        for row in rows:
            row.reconciled_at = None
            reopened += 1
    if reopened:
        session.flush()
        log.info("reconcile.reopened_for_rebooking", buyer=buyer.key, messages=reopened)
    return reopened


def reconcile_from_record(
    session: Session, buyer: Buyer, *, actor: str = "scheduler"
) -> ReconcileReport | None:
    """Make the books agree with what the buyer has said since the last time we looked.

    This is the piece that used to be a placeholder. The record has held every ``Congrats``,
    receipt and refusal since **D39**, with the time each was sent, and nothing read it — so
    a sale sat *pending* until a person clicked ✓, and the modal's promise that a sale "is
    marked verified once the buyer's own credit message is reconciled" was a promise about a
    job that did nothing.

    **Applied once, marked on the message.** This used to keep a cursor per buyer in
    ``settings`` holding the last ``buyer_messages.id`` read, and on 2026-09-03 that cursor
    silently switched the whole feature off: the previous Telegram account was deleted, its
    messages cascaded away, SQLite reused the id space, and the surviving cursor was left at
    **9065 against a table whose highest id was 2,927**. `id > since` matched nothing, for
    every buyer, on every run — so eleven credits, three refusals and 130 unbooked sales sat
    on record unread while the Sales page called them pending and overdue.

    A cursor is a fact about our reading and it outlived the rows it pointed into.
    ``reconciled_at`` is a fact about the message: it cannot point past the end of anything, it
    survives a re-sync, and a message that comes back after a deletion is unapplied again —
    which is what was wanted all along. ``ingest`` is idempotent, so applying one twice costs a
    ``sales_already_known`` and changes nothing.

    Messages are applied in the order they were sent, with their own timestamps, per connected
    account (a buyer keeps a separate chat and a separate balance with each). Returns ``None``
    when there is nothing new.

    The record is re-read first (:func:`reread_unparsed`), so a sentence the parser learned
    since a message was stored is applied on this pass rather than never — and
    :func:`reopen_mistaken_hand_sales` puts back the messages that name a number whose hand
    sale was filed under the wrong buyer, so the correction reaches the rows already on the
    books and not only the ones still to come.
    """
    reread_unparsed(session, buyer)
    reopen_mistaken_hand_sales(session, buyer)
    rows = session.scalars(
        select(BuyerMessage)
        .where(
            BuyerMessage.buyer_id == buyer.id,
            BuyerMessage.outgoing.is_(False),
            BuyerMessage.reconciled_at.is_(None),
            BuyerMessage.event_kind.in_(_RECORD_KINDS),
        )
        .order_by(BuyerMessage.sent_at, BuyerMessage.id)
    ).all()
    if not rows:
        return None

    merged = ReconcileReport(buyer_key=buyer.key)
    by_seller: dict[int, list[BuyerMessage]] = {}
    for row in rows:
        by_seller.setdefault(row.seller_account_id, []).append(row)
    for seller_id, batch in by_seller.items():
        report = ingest(
            session,
            buyer,
            [(row.text, row.sent_at, row.buttons) for row in batch],
            source=RECONSTRUCTED,
            actor=actor,
            seller_account_id=seller_id,
        )
        merged.messages_read += report.messages_read
        merged.events_parsed += report.events_parsed
        merged.sales_recorded += report.sales_recorded
        merged.sales_already_known += report.sales_already_known
        merged.sales_verified += report.sales_verified
        merged.accounts_marked_sold += report.accounts_marked_sold
        merged.accounts_rejected += report.accounts_rejected
        merged.accounts_blocked += report.accounts_blocked
        merged.unknown_to_us += report.unknown_to_us
        merged.sales_rebooked += report.sales_rebooked
        merged.revenue_cents += report.revenue_cents
        merged.balance = report.balance or merged.balance

    applied = utcnow()
    for row in rows:
        row.reconciled_at = applied
    log.info(
        "reconcile.record",
        buyer=buyer.key,
        messages=len(rows),
        verified=len(merged.sales_verified),
        new_sales=merged.sales_recorded,
        blocked=len(merged.accounts_blocked),
        unknown_to_us=len(merged.unknown_to_us),
    )
    return merged
