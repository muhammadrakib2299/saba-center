"""A person can mark a sale refused, and stuck sales are on a worklist (**D142**, the owner,
2026-11-18).

The bell's notice for money past the buyer's window said *"Ask the buyer, or mark them
refused"* — and no route did that: `/sales/{id}` had *adjust*, *verify* and *unverify*. A sale
whose buyer would not pay, or had handed the number back where this app does not read, stayed
*waiting* for ever, and since **D140** it also keeps the number held back from every other buyer.
And a sale the buyer would not verify while a session was live (*blocked*) never counted as
overdue at all, however long past its deadline.

Now ``POST /sales/{id}/refuse`` marks it, with a reason, through `refusals`' own function — so
every figure reads it as a refusal — audited, and undone by ``/unrefuse`` (a person's own
refusal only) or by *Mark verified*. The notice names the action and lists the numbers, and a
blocked sale past its deadline is on it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from people import a_person, a_program
from pydantic import ValidationError
from sqlalchemy import select

from app.server.api import schemas
from app.server.api.deps import ForbiddenError
from app.server.api.routes import sales as sales_routes
from app.server.domain.buyer_messages import parse_event
from app.server.domain.errors import ConflictError
from app.server.domain.states import Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AuditEvent, Buyer, Offer, Sale
from app.server.schema import ensure_schema
from app.server.services import notifications, refusals, reporting

PHONE, OTHER = "5215550000101", "5215550000102"


@pytest.fixture
def books():
    ensure_schema()
    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(buyer)
        session.flush()
        ids = {}
        for phone, blocked in ((PHONE, False), (OTHER, True)):
            offer = Offer(account_phone=phone, buyer_id=buyer.id, dry_run=False)
            session.add(offer)
            session.flush()
            sale = Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=phone,
                price_cents=45,
                sold_at=utcnow() - timedelta(days=2),
                verification_deadline_at=utcnow() - timedelta(hours=6),
                blocked_at=utcnow() - timedelta(days=1) if blocked else None,
                source="app",
            )
            session.add(sale)
            session.flush()
            ids[phone] = sale.id
    return ids


def _door(name: str):
    """The route, asked for by name: before D142 there was none, and that is the finding."""
    door = getattr(sales_routes, name, None)
    assert door is not None, f"nothing can mark a sale refused: there is no `{name}`"
    return door


def _request(**fields):
    shape = getattr(schemas, "SaleRefuseRequest", None)
    assert shape is not None, "nothing can mark a sale refused: there is no request for it"
    return shape(**fields)


def _refuse(sale_id: int, reason: str = "unpaid", note: str | None = None, who=None):
    with session_scope() as session:
        return _door("refuse_sale")(
            sale_id,
            _request(reason=reason, note=note),
            session=session,
            principal=who or a_person(),
        )


def _notice(key: str) -> dict | None:
    with session_scope() as session:
        return next((row for row in notifications.collect(session) if row["key"] == key), None)


def test_a_person_marks_a_waiting_sale_refused_and_every_figure_reads_it(books):
    answer = _refuse(books[PHONE], "unpaid", "nothing came after the window")

    assert answer.rejected_at is not None
    with session_scope() as session:
        sale = session.get(Sale, books[PHONE])
        assert sale.rejected_at is not None and sale.verified_at is None
        (row,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "sale.refused_by_hand")
        ).all()
        assert row.after["reason"] == "unpaid" and row.note == "nothing came after the window"
        tiles = sales_routes.summary(from_=None, to=None, seller=None, session=session, _="t")
        assert tiles.rejected_count == 1 and tiles.gross_cents == 45, "only the other one is money"
        assert reporting.dashboard(session)["unverified_money_cents"] == 45


def test_a_paid_sale_is_not_refused_by_hand(books):
    with session_scope() as session:
        session.get(Sale, books[PHONE]).verified_at = utcnow()
    with pytest.raises(ConflictError):
        _refuse(books[PHONE])


def test_it_is_a_persons_word_not_a_programs(books):
    """The door turns a key away whatever its scopes, and the API document says so."""
    from app.server.api import deps
    from app.server.api.openapi import api_routes
    from app.server.main import create_app

    _door("refuse_sale")
    with pytest.raises(ForbiddenError):
        deps.require_a_persons_word(principal=a_program("sales.manage"))
    doors = {
        path: route
        for path, route in api_routes(create_app())
        if path.startswith("/api/v1/sales/{sale_id}/")
    }
    for path in ("/api/v1/sales/{sale_id}/refuse", "/api/v1/sales/{sale_id}/unrefuse"):
        assert deps.what_a_route_asks(doors[path]).refuses_a_key("POST"), path


def test_something_else_says_what(books):
    with pytest.raises(ValidationError):
        _request(reason="other")
    with pytest.raises(ValidationError):
        _request(reason="the buyer was rude")


def test_a_persons_refusal_is_undone_and_a_buyers_is_not(books):
    _refuse(books[PHONE])
    with session_scope() as session:
        answer = _door("unrefuse_sale")(books[PHONE], session=session, principal=a_person())
        assert answer.rejected_at is None
    with session_scope() as session:
        assert session.get(Sale, books[PHONE]).rejected_at is None
        assert session.scalar(select(AuditEvent.id).where(AuditEvent.action == "sale.unrefused"))

    # The buyer's own refusal (D62) is not this screen's to overturn.
    with session_scope() as session:
        sale = session.get(Sale, books[OTHER])
        offer = session.get(Offer, sale.offer_id)
        refusals.apply(
            session,
            buyer_name="TG-LioN",
            offer=offer,
            event=parse_event(f"❄️ Freeze +{OTHER} No Add"),
            sale=sale,
            actor="test",
        )
    with session_scope() as session, pytest.raises(ConflictError):
        _door("unrefuse_sale")(books[OTHER], session=session, principal=a_person())


def test_marking_it_paid_is_the_other_way_back(books):
    _refuse(books[PHONE])
    with session_scope() as session:
        sales_routes.verify_sale(books[PHONE], session=session, _="t")
    with session_scope() as session:
        sale = session.get(Sale, books[PHONE])
        assert sale.verified_at is not None and sale.rejected_at is None


def test_the_worklist_names_the_action_and_counts_a_blocked_sale_past_its_deadline(books):
    notice = _notice("sales_overdue")

    assert notice is not None
    assert notice["count"] == 2, "the blocked sale past its deadline was not counted"
    assert sorted(notice["phones"]) == sorted([PHONE, OTHER])
    assert "Mark refused" in notice["detail"]

    _refuse(books[PHONE])
    _refuse(books[OTHER], "refused", "the buyer said so in its app")
    assert _notice("sales_overdue") is None, "a refused sale is off the worklist"
