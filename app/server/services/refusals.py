"""A buyer's refusal after the hand-over, read wherever it arrives (**D62**).

TG GET does not refuse a spam-limited account when the number is submitted. It takes the
number, asks for the login code, signs in, answers *"Account received … Price ( 0.40 )"* —
and then, a few seconds to a minute later, **edits that same bubble** into

    📵 | Number +447932325217 🇬🇧 rejected due to spam!
    🔓 : TGX0gQ

By then the run has read the receipt, signed the account out (**D29**: a buyer that will not
credit while our session is live is owed the sign-out on the receipt) and moved on to the next
number. Nothing was listening. On 2026-09-05 nine of twelve accounts in one run and five of five
in an earlier batch ended this way, and every one stayed *sold* with a *pending* sale of $0.40 —
money that will never come, shown as money still expected, and an account the books called sold
that the buyer had handed back. The console said *Signed out* for each, which was true and was
not the news.

This module is the one place that knows what a refusal after the hand-over means:

* the **sale** is void — ``rejected_at`` is set, so nothing counts it or chases it;
* the **offer** is closed on the buyer's word — verdict ``rejected``, and an offer that was
  waiting for a person (a sign-out that failed) is closed rather than retried, because the retry
  would sign out an account the buyer has already refused;
* the **account** is set aside with the fate the operator's own button already files a
  spam-blocked number under — **frozen** — and a note saying who refused it, when, whether our
  session was already gone, and the code the buyer handed back.

Three readers call it and they must agree: the run's own read-back after every settlement and
again before it ends (:func:`read_back`), the six-hourly record pass (``reconciliation``), and
the marker that names the refusal when it lands inside the dialogue (``selling._offer_one``).
Idempotent throughout: the same message read twice changes nothing the second time.

**Only a refusal the buyer had the account for.** A refusal *before* the hand-over — a frozen
number, a full country, a duplicate — leaves the account exactly where it was, because nothing
was spent; it is not this module's business.

**Only a refusal of the hand-over the sale now records** (the audit of 2026-11-18). A pair has
one row (`ledger`), and a number refused, released and sold again to the same buyer re-opens it
for the later offer. A refusal written before that offer began is about the earlier hand-over:
read late, it used to void the sale that stands now and set aside an account sold since.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.buyer_messages import BuyerEvent, EventKind
from ..domain.states import OfferStage, OfferState, Verdict
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Buyer, Offer, Sale
from ..infra.telegram import PinnedPeer
from . import audit, inventory

log = get_logger("refusals")

#: What the offer says once the buyer has handed the number back. The console reads it.
REFUSED_AFTER_HANDOVER = "buyer.refused_after_handover"

#: How many messages a run reads back after a settlement. A run writes about three lines per
#: account into the chat — the number, the buyer's one bubble (edited in place, so one id), the
#: login code — and the read happens after every account, so only the tail has to fit.
READ_BACK_LIMIT = 60

#: How far a buyer's message date may sit behind the moment an offer began and still be about
#: it. Message dates are Telegram's clock and the offer's is ours, and a few seconds either way
#: must not turn a refusal of this hand-over into one of the last (the same allowance
#: `selling.SERVICE_CHAT_CLOCK_SLACK_S` gives the login code).
CLOCK_SLACK = timedelta(seconds=15)


def is_spam(event: BuyerEvent) -> bool:
    """A refusal *because the account is spam-limited*, as opposed to any other refusal."""
    return event.kind is EventKind.REJECTED and event.detail.startswith("refused as spam")


def had_the_account(offer: Offer, sale: Sale | None) -> bool:
    """Was the buyer holding the number when it refused it? The receipt, the sign-out or a sale
    on the books each say so. A refusal before any of them cost nothing and changes nothing."""
    return bool(offer.handover_ack_at or offer.signed_out or sale is not None)


def about_an_earlier_hand_over(session: Session, sale: Sale, when: datetime) -> bool:
    """Was a refusal written at ``when`` written before the hand-over this sale now records?

    The hand-over begins when its offer does (``queued_at``) — not when the sale was booked.
    TG GET refuses by *editing* its receipt, and an edit keeps the receipt's date, which is
    before the sale is written (**D62**); measured against the booking, every such refusal
    would read as an old one. A sale with no offer to measure from is taken as it always was.
    """
    current = session.get(Offer, sale.offer_id) if sale.offer_id is not None else None
    if current is None or current.queued_at is None:
        return False
    return when < current.queued_at - CLOCK_SLACK


@dataclass
class Refusal:
    """What one refusal changed. All false is a refusal already on the books."""

    sale_voided: bool = False
    offer_closed: bool = False
    account_set_aside: bool = False


def apply(
    session: Session,
    *,
    buyer_name: str,
    offer: Offer,
    event: BuyerEvent,
    sale: Sale | None,
    actor: str,
    when: datetime | None = None,
    handed_over: bool | None = None,
) -> Refusal:
    """Record a refusal against the offer, the sale and — after a hand-over — the account.

    ``handed_over`` is derived from the offer and the sale unless the caller knows better: the
    run does, when the refusal lands inside its own dialogue before anything is on the books.
    """
    out = Refusal()
    when = when or utcnow()

    # A refusal of the *earlier* hand-over, read only now — a sentence the parser learned since
    # it was stored (`reconciliation.reread_unparsed`), or a first sync paging ninety days back.
    # The pair's row has since been re-opened for a later offer and describes that sale; the
    # account has been handed over again since. Neither is this refusal's. The offer it was
    # about — the earlier one — still hears it, unless that is the offer the sale stands on.
    if sale is not None and about_an_earlier_hand_over(session, sale, when):
        if offer.id != sale.offer_id and offer.verdict is not Verdict.SOLD:
            offer.verdict = Verdict.REJECTED
            offer.error_detail = event.detail or None
            offer.price_cents = 0
        log.info(
            "refusal.about_an_earlier_hand_over",
            offer_id=offer.id,
            sale_id=sale.id,
            phone=offer.account_phone,
        )
        return out

    # The same guard the sale carries below, for the same reason: a credit already read is a
    # fact, and a later refusal does not unmake it. The offer had no guard at all, so a refusal
    # arriving after the money landed zeroed the offer while the sale kept its price -- leaving
    # the two halves of one transaction disagreeing permanently, with nothing on any screen to
    # say which was right.
    if sale is None or sale.verified_at is None:
        offer.verdict = Verdict.REJECTED
        offer.error_detail = event.detail or None
        offer.price_cents = 0

    # Tell the *sale*, not just the offer. `rejected_at` was read in three places and written
    # in none until §101: `notifications` excludes rejected sales from its overdue notice and
    # `reporting` from its unverified count, and neither exclusion could fire, so a sale the
    # buyer had refused sat *pending* for ever. Only ever set on a sale that has not been
    # verified: a credit already read is a fact, and a later refusal does not unmake it.
    if sale is not None and sale.verified_at is None and sale.rejected_at is None:
        sale.rejected_at = when
        sale.blocked_at = None  # not waiting on our sign-out any more; it is over
        out.sale_voided = True

    if handed_over is None:
        handed_over = had_the_account(offer, sale)
    if not (handed_over and is_spam(event)):
        return out

    # An offer waiting for a person — a sign-out that failed — is closed on the buyer's word.
    # The retry it was waiting for would sign out an account the buyer has already refused.
    if offer.state in (OfferState.NEEDS_ATTENTION, OfferState.CLASSIFIED):
        offer.state = OfferState.SETTLED
        offer.settled_at = offer.settled_at or when
        offer.stage = OfferStage.DONE
        offer.stage_at = when
        out.offer_closed = True
    if offer.error_code in (None, "settlement.logout_failed", "settlement.pending"):
        offer.error_code = REFUSED_AFTER_HANDOVER

    account = session.scalar(
        select(Account).where(Account.phone == offer.account_phone, Account.deleted_at.is_(None))
    )
    if account is not None:
        out.account_set_aside = inventory.refuse_after_handover(
            session,
            account,
            buyer_name=buyer_name,
            event=event,
            signed_out=bool(offer.signed_out),
            when=when,
            actor=actor,
            offer_id=offer.id,
        )

    if out.offer_closed or out.account_set_aside:
        audit.record(
            session,
            action="offer.refused_after_handover",
            actor=actor,
            entity_type="offer",
            entity_id=offer.id,
            run_id=offer.run_id,
            after={
                "phone": offer.account_phone,
                "detail": event.detail,
                "code": event.code,
                "signed_out": bool(offer.signed_out),
                "sale_voided": out.sale_voided,
                "account_set_aside": out.account_set_aside,
            },
        )
        log.info(
            "offer.refused_after_handover",
            offer_id=offer.id,
            phone=offer.account_phone,
            signed_out=bool(offer.signed_out),
            sale_voided=out.sale_voided,
            account_set_aside=out.account_set_aside,
        )
    return out


async def read_back(
    seller_client,
    peer: PinnedPeer,
    *,
    buyer_id: int,
    seller_account_id: int | None,
    run_id: int,
    since: datetime,
    actor: str,
) -> list[str]:
    """After a settlement, and again before the run ends: what has the buyer said since?

    One history read of the buyer's chat — the *current* text of each bubble, so an edit is
    read as what it became — stored on the record like any other read, and applied through the
    same record pass the six-hourly job runs. Returns the numbers of this run's offers that now
    stand refused, so the run can say so while it is still on screen.

    Best-effort by design: a chat that could not be read this second is read after the next
    account, at the end of the run, and by the record pass six hours on. A run must never fail
    because a read-back did.
    """
    from . import buyer_history, reconciliation

    try:
        messages = await seller_client.history(peer, limit=READ_BACK_LIMIT, since=since)
    except Exception as exc:
        log.info("run.read_back_failed", run_id=run_id, error=str(exc)[:200])
        return []

    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        if buyer is None:  # pragma: no cover - deleted mid-run
            return []
        if seller_account_id is not None and messages:
            buyer_history.store_buyer_messages(
                session,
                buyer=buyer,
                seller_id=seller_account_id,
                peer_id=peer.peer_id,
                messages=messages,
                floor=since,
            )
        reconciliation.reconcile_from_record(session, buyer, actor=actor)
        refused = session.scalars(
            select(Offer.account_phone).where(
                Offer.run_id == run_id, Offer.verdict == Verdict.REJECTED
            )
        ).all()
    return list(refused)
