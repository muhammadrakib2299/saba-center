# ruff: noqa: F811 — see the import of `env` below
"""A hand sale filed under the wrong buyer and marked paid is still one sale.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **P5**). A hand sale filed
under a buyer that has no record of the number is moved to the buyer whose own chat proves it
took the number (§210) — while it is *open*. Once the operator had pressed **Mark paid** it
was passed over, on the argument that a verified sale is no longer a typo. But nothing else
was done about it either: the right buyer's credit found no sale under its own name and
booked one. One hand-over, two paid sales, the money counted twice.

A sale that passes every other rule of that move can only have been marked paid **by hand**:
a buyer that had credited it would have mentioned the number, and that already rules the
move out. So the right buyer's credit — and only the credit, the one message that would
otherwise write the second sale — moves it. What a person asserted gives way to what a buyer
said; everything else about a paid sale stays where it was.
"""

from __future__ import annotations

from sqlalchemy import func, select

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture (F811).
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
    tglion_credit,
    tglion_receipt,
)

from app.server.api.routes.sales import verify_sale
from app.server.domain.states import Transport
from app.server.infra.db import utcnow
from app.server.infra.models import AuditEvent, Buyer, BuyerMessage, Sale, SellerAccount
from app.server.services import consistency, ledger, manual_sales
from app.server.services.reconciliation import ingest

A = "526862462272"
THE_WRONG_BUYER = "newone"
TYPED_BY_HAND, CREDITED = 120, 90


def _sold_by_hand_under_the_wrong_buyer(env, *, marked_paid: bool) -> int:
    """The operator sells the number to TG-LioN and picks NewOne in the drawer."""
    _seed(env, scripts={A: []})
    with env["sf"]() as session:
        session.add(
            Buyer(
                key=THE_WRONG_BUYER,
                display_name="NewOne",
                bot_handle="newone_bot",
                peer_id=777000111,
                active=True,
                transport=Transport.BOT_CHAT,
            )
        )
        session.flush()
        booked = manual_sales.record(
            session, A, buyer_key=THE_WRONG_BUYER, price_cents=TYPED_BY_HAND, actor="operator"
        )
        if marked_paid:
            verify_sale(booked["sale_id"], session=session, _="operator")
        session.commit()
        return int(booked["sale_id"])


def _the_wrong_buyer_names_the_number_too(env) -> None:
    """A message about the number in the other buyer's own chat: it did take it."""
    with env["sf"]() as session:
        wrong = session.scalar(select(Buyer).where(Buyer.key == THE_WRONG_BUYER))
        seller = session.scalar(select(SellerAccount))
        session.add(
            BuyerMessage(
                buyer_id=wrong.id,
                seller_account_id=seller.id,
                peer_id=wrong.peer_id,
                message_id=1,
                outgoing=False,
                text=f"+{A} received",
                event_phone=A,
                sent_at=utcnow(),
            )
        )
        session.commit()


def _tglion_says(env, *texts: str) -> None:
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        ingest(session, buyer, list(texts), actor="test")
        session.commit()


def _sales(env) -> list[tuple[str, bool, int]]:
    """Every sale for the number: whose, whether paid, and what it is worth."""
    with env["sf"]() as session:
        return [
            (
                session.get(Buyer, sale.buyer_id).key,
                sale.verified_at is not None,
                ledger.net_cents(session, sale),
            )
            for sale in session.scalars(
                select(Sale).where(Sale.account_phone == A).order_by(Sale.id)
            )
        ]


def test_the_credit_moves_the_paid_hand_sale_and_books_no_second_one(env):
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)

    _tglion_says(env, tglion_credit(A, price="0.90"))

    assert _sales(env) == [("tglion", True, CREDITED)]


def test_the_money_is_counted_once(env):
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)

    _tglion_says(env, tglion_receipt(A, price="0.90"), tglion_credit(A, price="0.90"))

    assert sum(net for _buyer, _paid, net in _sales(env)) == CREDITED


def test_the_figure_typed_by_hand_is_kept_and_the_difference_is_a_row(env):
    """B19, as for every other credit: nothing anyone stated is edited."""
    sale_id = _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)

    _tglion_says(env, tglion_credit(A, price="0.90"))

    with env["sf"]() as session:
        sale = session.get(Sale, sale_id)
        assert sale.price_cents == TYPED_BY_HAND
        assert ledger.net_cents(session, sale) == CREDITED


def test_the_trail_says_the_buyer_was_corrected(env):
    sale_id = _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)

    _tglion_says(env, tglion_credit(A, price="0.90"))

    with env["sf"]() as session:
        moved = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "sale.buyer_corrected")
        ).all()
    assert [(row.entity_id, row.after["from"], row.after["to"]) for row in moved] == [
        (str(sale_id), THE_WRONG_BUYER, "tglion")
    ]


def test_an_open_hand_sale_is_moved_as_it_always_was(env):
    """§210, unchanged: the receipt moves it, the credit pays it."""
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=False)

    _tglion_says(env, tglion_receipt(A, price="0.90"), tglion_credit(A, price="0.90"))

    assert _sales(env) == [("tglion", True, CREDITED)]


def test_only_the_credit_moves_a_paid_sale(env):
    """A receipt is a promise. A sale a person marked paid is moved by money, nothing less —
    and the credit behind the receipt then moves it."""
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)

    _tglion_says(env, tglion_receipt(A, price="0.90"))
    assert _sales(env) == [(THE_WRONG_BUYER, True, TYPED_BY_HAND)]

    _tglion_says(env, tglion_credit(A, price="0.90"))
    assert _sales(env) == [("tglion", True, CREDITED)]


def test_a_buyer_that_knows_the_number_keeps_its_sale(env):
    """Two buyers that both name one number is a number sold twice, not a dropdown mistake:
    nothing is moved, and the report below is what says so."""
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)
    _the_wrong_buyer_names_the_number_too(env)

    _tglion_says(env, tglion_credit(A, price="0.90"))

    assert _sales(env) == [(THE_WRONG_BUYER, True, TYPED_BY_HAND), ("tglion", True, CREDITED)]


# ------------------------------------------------------------- the nightly reading


def _paid_twice(env) -> list[str]:
    with env["sf"]() as session:
        return [
            phone
            for finding in consistency.check(session)
            if finding.key == "paid_by_two_buyers"
            for phone in finding.phones
        ]


def test_a_number_two_buyers_have_paid_for_is_reported(env):
    """What P5 left behind on a machine that had it, and a number genuinely sold twice."""
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)
    _the_wrong_buyer_names_the_number_too(env)
    _tglion_says(env, tglion_credit(A, price="0.90"))

    assert _paid_twice(env) == [A]
    with env["sf"]() as session:
        (finding,) = [f for f in consistency.check(session) if f.key == "paid_by_two_buyers"]
    assert finding.money is True
    assert finding.fix, "a finding nobody can act on"


def test_one_sale_is_not_reported(env):
    _sold_by_hand_under_the_wrong_buyer(env, marked_paid=True)
    _tglion_says(env, tglion_credit(A, price="0.90"))

    with env["sf"]() as session:
        assert session.scalar(select(func.count(Sale.id))) == 1
    assert _paid_twice(env) == []
