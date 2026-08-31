"""A sale the buyer will not verify while our session is live waits on the sign-out, not the clock.

TG GET refuses to verify a number it can still see a live session on:

    Cannot verify the account with number +5977664410, you have an active session you haven't
    logged out from. Please wait 24 hours to verify the number ⏰•

Before this, a hand-sale to TG GET counted down to the buyer's ordinary one-hour window, so an
hour after the sale the Sales page read *"overdue"* — pointing the operator at the buyer when
the fix was ours (sign the account out). Now the block is read for its own 24-hour wait, the
sale is marked blocked, and the Window column says so. When the credit finally lands the block
clears and the sale verifies.

These are TG GET's formats; other buyers carry their own, parsed by their own patterns.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Sale
from app.server.services import manual_sales, reconciliation
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "5977664410"
BUYER = "tg_get2"

RECEIPT = (
    "Account received\n"
    "Number • +5977664410 [ 🇸🇷 ]\n"
    "Price ( 0.70 )\n"
    "! Account will be automatically verified after 3600 seconds •"
)
BLOCKED = (
    "Cannot verify the account with number +5977664410, you have an active session you "
    "haven't logged out from. Please wait 24 hours to verify the number ⏰•"
)
CREDITED = (
    "🎉 Congratulations, the number +5977664410 has been verified and 0.70$ has been added "
    "to your account ✅"
)


# ---------------------------------------------------------------- the parser


def test_the_active_session_block_carries_its_own_24_hour_wait() -> None:
    event = parse_event(BLOCKED)
    assert event is not None
    assert event.kind is EventKind.BLOCKED
    assert event.phone == "5977664410"
    assert event.verification_seconds == 24 * 3600, "the buyer said 24 hours, not the default hour"


def test_the_credit_message_reads_as_a_sale() -> None:
    event = parse_event(CREDITED)
    assert event is not None
    assert event.kind is EventKind.SOLD
    assert event.price_cents == 70


# ---------------------------------------------------------------- reconciliation


@pytest.fixture()
def sold_by_hand(data_dir: Path, tmp_path: Path):
    """A TG GET sale recorded by hand, pending, with the buyer's default one-hour window."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=70, sign_out=False
        )
    return result["sale_id"]


def _ingest(*messages: str) -> None:
    with session_scope() as session:
        reconciliation.ingest(session, get_buyer(session, BUYER), list(messages))


def test_the_block_marks_the_sale_and_resets_the_window_to_24_hours(sold_by_hand: int) -> None:
    _ingest(BLOCKED)

    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.blocked_at is not None, "the sale is blocked on our sign-out"
        assert sale.verified_at is None
        # The window is the buyer's stated 24 hours from the block, not the ordinary hour.
        left = sale.verification_deadline_at - utcnow()
        assert timedelta(hours=23) < left <= timedelta(hours=24)


def test_the_receipt_window_reaches_the_sale_row(sold_by_hand: int) -> None:
    """A receipt read after the sale updates the sale's deadline — anchored to the sale, so a
    late read does not push the window forward."""
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        sold_at = sale.sold_at
    _ingest(RECEIPT)
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.verification_deadline_at == sold_at + timedelta(seconds=3600)


def test_the_credit_clears_the_block_and_verifies(sold_by_hand: int) -> None:
    _ingest(BLOCKED)
    _ingest(CREDITED)

    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.verified_at is not None, "the credit finalised the sale"
        assert sale.blocked_at is None, "a credited sale is no longer blocked"
