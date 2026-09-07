"""A sale the buyer refused is not money, and must not be counted as any.

Two holes from the 2026-09-07 audit, both the same shape — the *sale* row learned about a
refusal and the things that add sales up did not.

**The ledger.** ``reporting.dashboard`` sums ``Sale.price_cents`` filtered only by ``sold_at``,
and ``BuyerOut.revenue_cents`` the same, so *Earned today*, *Earned this week*, ``sold_today``
and a buyer card's revenue all include voided sales. ``/sales/summary`` gets it right, which is
exactly why the two disagree on screen — and a dashboard that disagrees with the page it links
to is worse than one that is merely wrong.

The buyer card draws the line in a different place from the dashboard, deliberately. **A
refused sale is still a sale on the books** — it happened, and the card has always counted it —
but the money went back. So the count includes it, the revenue does not, and ``refused_count``
names it outright beside the total. The first version of this fix excluded it from both and
broke the test that had written that decision down; the dashboard's *Earned* and ``sold_today``
tiles are a claim about today's trading, which is why both are filtered there.

**The offer.** ``refusals.apply`` sets ``verdict = REJECTED`` and ``price_cents = 0``
*unconditionally*. Only the sale is guarded by ``verified_at is None``, with the reason written
on it: *"a credit already read is a fact, and a later refusal does not unmake it."* The offer
beside it had no such guard, so a late refusal on a paid sale zeroed the offer's price while the
sale kept its money — leaving the two halves of one transaction disagreeing permanently.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.server.domain.states import OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, Offer, Sale

PHONE = "66820937389"


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
    if buyer is None:
        buyer = Buyer(
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=7791593059,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _sold(session, buyer, *, cents: int, refused: bool, phone: str = PHONE) -> Sale:
    when = utcnow() - timedelta(hours=1)
    offer = Offer(
        account_phone=phone,
        buyer_id=buyer.id,
        state=OfferState.SETTLED,
        dry_run=False,
        queued_at=when,
        settled_at=when,
        price_cents=cents,
    )
    session.add(offer)
    session.flush()
    sale = Sale(
        offer_id=offer.id,
        buyer_id=buyer.id,
        account_phone=phone,
        price_cents=cents,
        currency="USD",
        price_source="bot_field",
        sold_at=when,
        verified_at=when,
        rejected_at=when if refused else None,
        source="buyer_history",
    )
    session.add(sale)
    session.flush()
    return sale


def test_the_dashboard_does_not_count_a_refused_sale_as_earned(data_dir) -> None:
    from app.server.services import reporting

    with session_scope() as session:
        buyer = _buyer(session)
        _sold(session, buyer, cents=70, refused=False)
        _sold(session, buyer, cents=200, refused=True, phone="33775774615")
        session.flush()
        out = reporting.dashboard(session)

    assert out["earned_today_cents"] == 70, "the refused 200c is not money"
    assert out["sold_today"] == 1, "and it is not a sale either"


def test_a_buyer_card_does_not_count_a_refused_sale_as_revenue(data_dir, client) -> None:
    with session_scope() as session:
        buyer = _buyer(session)
        _sold(session, buyer, cents=70, refused=False)
        _sold(session, buyer, cents=200, refused=True, phone="33775774615")

    from app.server.api.routes.buyers import _to_out

    with session_scope() as session:
        out = _to_out(session, _buyer(session))

    assert out.revenue_cents == 70, "the refused 200c is not banked"
    assert out.sales_count == 2, "but a refused sale is still a sale on the books"
    assert out.refused_count == 1, "and it is named outright beside the total"


def test_a_refusal_does_not_rewrite_the_offer_once_the_money_has_landed(data_dir) -> None:
    """The guard the sale already had, mirrored onto the offer beside it."""
    from app.server.domain.buyer_messages import BuyerEvent, EventKind
    from app.server.services import refusals

    with session_scope() as session:
        buyer = _buyer(session)
        sale = _sold(session, buyer, cents=70, refused=False)
        offer = session.get(Offer, sale.offer_id)
        event = BuyerEvent(EventKind.REJECTED, PHONE, detail="rejected due to spam!", raw="x")

        refusals.apply(
            session,
            offer=offer,
            sale=sale,
            event=event,
            actor="test",
            when=datetime.now(UTC),
            buyer_name="BOT - STAR",
        )
        session.flush()

        assert sale.price_cents == 70, "a credit already read is a fact"
        assert sale.rejected_at is None
        assert offer.price_cents == 70, "the offer must not be zeroed behind a verified sale"
        assert offer.verdict is not Verdict.REJECTED


def test_a_refusal_still_voids_a_sale_that_was_never_verified(data_dir) -> None:
    """The guard must not swallow the case it exists for."""
    from app.server.domain.buyer_messages import BuyerEvent, EventKind
    from app.server.services import refusals

    with session_scope() as session:
        buyer = _buyer(session)
        sale = _sold(session, buyer, cents=70, refused=False)
        sale.verified_at = None
        session.flush()
        offer = session.get(Offer, sale.offer_id)
        event = BuyerEvent(EventKind.REJECTED, PHONE, detail="rejected due to spam!", raw="x")

        refusals.apply(
            session,
            offer=offer,
            sale=sale,
            event=event,
            actor="test",
            when=datetime.now(UTC),
            buyer_name="BOT - STAR",
        )
        session.flush()

        assert sale.rejected_at is not None
        assert offer.verdict is Verdict.REJECTED
        assert offer.price_cents == 0
