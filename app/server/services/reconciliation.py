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

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.buyer_messages import BuyerEvent, EventKind, parse_balance, parse_events
from ..domain.states import AccountEventKind, Availability, Liveness, OfferState, Verdict
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Buyer, BuyerBalanceRow, Offer, Sale, SaleAdjustment
from . import audit

log = get_logger("reconcile")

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
    revenue_cents: int = 0
    balance: dict | None = None

    @property
    def summary(self) -> str:
        return (
            f"{self.events_parsed} events · {self.sales_recorded} new sales "
            f"(${self.revenue_cents / 100:.2f}) · {len(self.sales_verified)} confirmed "
            f"· {len(self.accounts_marked_sold)} accounts marked sold "
            f"· {len(self.unknown_to_us)} unrecognised"
        )


def _find_sale(session: Session, buyer_id: int, phone: str) -> Sale | None:
    return session.scalar(
        select(Sale).where(Sale.buyer_id == buyer_id, Sale.account_phone == phone)
    )


def _find_offer(session: Session, buyer_id: int, phone: str) -> Offer | None:
    return session.scalar(
        select(Offer)
        .where(Offer.buyer_id == buyer_id, Offer.account_phone == phone)
        .order_by(Offer.id.desc())
    )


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


def ingest(
    session: Session,
    buyer: Buyer,
    messages: list[str],
    *,
    source: str = "buyer_history",
    actor: str = "operator",
    seller_account_id: int | None = None,
) -> ReconcileReport:
    """Read a buyer's messages and make our books agree with them.

    Idempotent: re-running over the same messages records nothing twice, because a sale is
    keyed on (buyer, phone).
    """
    report = ReconcileReport(buyer_key=buyer.key, messages_read=len(messages))

    for text in messages:
        mirrored = record_balance(
            session, buyer, text, source=source, seller_account_id=seller_account_id
        )
        if mirrored is not None:
            report.balance = mirrored

    events = parse_events(messages)
    report.events_parsed = len(events)

    for event in events:
        if not event.phone:
            continue
        _apply(session, buyer, event, report, source=source, actor=actor)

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
) -> bool:
    """Finalise a recorded sale from the buyer's confirming message.

    TG-Lion's ``Congrats +phone Add $X`` is the money-credited event for a country that
    waited (Fiji: 18 hrs). A sale we already hold therefore flips from *pending* to
    *verified* here, and if the credited amount differs from what was booked, the
    difference is written as a SaleAdjustment (B19: corrections are new rows, history
    stays truthful).
    """
    now = utcnow()
    was_pending = sale.verified_at is None
    sale.verified_at = sale.verified_at or now
    # A credited sale is no longer blocked on our sign-out, whatever the buyer said before it
    # paid; and the offer's verdict, which may have read BLOCKED in between, is now SOLD.
    sale.blocked_at = None
    offer.verdict = Verdict.SOLD
    if not sale.raw_price_line:
        sale.raw_price_line = event.raw[:500]

    credited = event.price_cents
    if credited is not None and credited != sale.price_cents:
        session.add(
            SaleAdjustment(
                sale_id=sale.id,
                delta_cents=credited - sale.price_cents,
                reason=f"credited by {source}: {event.raw.strip()[:200]}",
                created_by=source,
                created_at=now,
            )
        )
        sale.price_cents = credited
        # The offer quoted this sale; leave it agreeing with the sale it produced, or the
        # Sell screen and the ledger show two different numbers for one hand-off.
        offer.price_cents = credited
    return was_pending


def _apply(
    session: Session,
    buyer: Buyer,
    event: BuyerEvent,
    report: ReconcileReport,
    *,
    source: str,
    actor: str,
) -> None:
    account = session.scalar(
        select(Account).where(Account.phone == event.phone, Account.deleted_at.is_(None))
    )
    if account is None and event.kind is EventKind.SOLD:
        report.unknown_to_us.append(event.phone)

    offer = _find_offer(session, buyer.id, event.phone)
    if offer is None:
        offer = Offer(
            account_id=account.id if account else None,
            account_phone=event.phone,
            buyer_id=buyer.id,
            state=OfferState.SETTLED,
            dry_run=False,
            source=source,
            queued_at=utcnow(),
            settled_at=utcnow(),
        )
        session.add(offer)
        session.flush()
    elif account is not None and offer.account_id is None:
        offer.account_id = account.id

    # The sale this event is about, if we already recorded one. The buyer's later messages —
    # the receipt's window, a "wait 24 hours" block, the credit — all land on this same row,
    # which is what the Sales page reads. Reconciliation used to update the *offer* and leave
    # the sale untouched, so the Window column never moved after the sale was first booked.
    sale = _find_sale(session, buyer.id, event.phone)

    if event.kind is EventKind.RECEIVED:
        offer.quoted_price_cents = event.price_cents
        if event.verification_seconds:
            # The receipt states how long the buyer holds the account before crediting
            # (TG GET's verification window; TG-Lion's per-country "wait time: 18 hrs").
            # The deadline is that far *ahead* — booking it as `now` would make every
            # waiting sale look overdue the instant it was received.
            offer.verification_deadline_at = utcnow() + timedelta(
                seconds=event.verification_seconds
            )
            # …and the sale's deadline moves with it, anchored to the sale rather than to now
            # so a receipt read a day after the sale does not push the window a day out.
            if sale is not None and sale.verified_at is None:
                sale.verification_deadline_at = sale.sold_at + timedelta(
                    seconds=event.verification_seconds
                )
        # Not `AWAITING_REPLY`: nothing of ours is in flight. Startup recovery turns every
        # awaiting-reply offer into `needs_attention` ("run.interrupted_awaiting_reply"), so
        # every reconcile used to manufacture a fresh crop of false alarms at the next boot.
        offer.state = OfferState.CLASSIFIED
        return

    # A progress signal, not an outcome: the buyer has started signing in and wants the
    # login code. It says nothing about whether the sale completed, so it must not reach the
    # verdict below — and least of all fall through to the sold branch.
    if event.kind is EventKind.CODE_REQUESTED:
        offer.state = OfferState.AWAITING_REPLY
        return

    # `.get`, not `[...]`. Every branch below returns except the last, so an unmapped kind
    # fell through to **sold** and wrote a Sale row for a message nobody had classified.
    # Failing closed on UNKNOWN is the only safe direction for a value that reaches money.
    offer.verdict = EVENT_VERDICT.get(event.kind, Verdict.UNKNOWN)
    offer.error_detail = event.detail or None

    if event.kind is EventKind.BLOCKED:
        # The buyer will not verify while our session is live, and it restarts its clock —
        # "Please wait 24 hours". The sale is not overdue on the buyer's ordinary 1-hour
        # window; it is pending on *our* sign-out. Record that on the sale so the Sales page
        # says "blocked — sign out" rather than counting down to a deadline that cannot come.
        report.accounts_blocked.append(event.phone)
        offer.sign_out_required = True
        if sale is not None and sale.verified_at is None:
            sale.blocked_at = utcnow()
            if event.verification_seconds:
                sale.verification_deadline_at = utcnow() + timedelta(
                    seconds=event.verification_seconds
                )
        return

    if event.kind in (EventKind.REJECTED, EventKind.FROZEN):
        report.accounts_rejected.append(event.phone)
        offer.price_cents = 0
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
        if _finalize_sale(session, sale, offer, event, source=source):
            report.sales_verified.append(event.phone)
    else:
        price = event.price_cents or 0
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=event.phone,
                account_country_iso=account.country_iso if account else None,
                price_cents=price,
                quoted_price_cents=offer.quoted_price_cents,
                price_source="bot_field",
                raw_price_line=event.raw[:500],
                sold_at=utcnow(),
                verified_at=utcnow(),
                source=source,
            )
        )
        offer.price_cents = price
        offer.price_source = "bot_field"
        report.sales_recorded += 1
        report.revenue_cents += price

    if account is not None and account.availability is not Availability.SOLD:
        previous = account.availability
        account.availability = Availability.SOLD
        account.liveness = Liveness.DEAD
        account.sold_offer_id = offer.id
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
