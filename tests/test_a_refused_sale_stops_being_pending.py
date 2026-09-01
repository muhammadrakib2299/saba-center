"""A sale the buyer refused is over, and the Sales page has to say so.

TG GET ends a sale it will not pay for like this:

    ⚠️ Number verification expired..
    - Number: +380964802015
    - Nothing was added to your balance..
    - Reason: Number deleted or withdrawn..

24 of them in ninety days. `rejected_at` has existed on `sales` since P1 and was **read in
three places and written in none**: `notifications` excludes rejected sales from its overdue
notice and `reporting` from its unverified count, and neither exclusion could ever fire. So a
refused sale sat *pending* for ever — money that will never come, displayed as money still
expected, and chased once a day for it.

The blocked branch three lines above it in `reconciliation._apply` has always recorded itself
on the sale. This is the same fact with a worse ending: blocked can still pay once we sign
out, refused never will.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Sale
from app.server.services import manual_sales, reconciliation
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "380964802015"
BUYER = "tg_get2"

REFUSED = (
    "⚠️ Number verification expired.. \n"
    "- Number: +380964802015\n"
    "- Nothing was added to your balance..\n"
    "- Reason: Number deleted or withdrawn.."
)
CREDITED = (
    "🎉 Congratulations, the number +380964802015 has been verified and 0.70$ has been added "
    "to your account ✅"
)
BLOCKED = (
    "Cannot verify the account with number +380964802015, you have an active session you "
    "haven't logged out from. Please wait 24 hours to verify the number ⏰•"
)


def test_the_refusal_reads_as_a_rejection() -> None:
    event = parse_event(REFUSED)
    assert event is not None
    assert event.kind is EventKind.REJECTED
    assert event.phone == PHONE


@pytest.fixture()
def sold_by_hand(data_dir: Path, tmp_path: Path):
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


def test_a_refusal_is_recorded_on_the_sale(sold_by_hand: int) -> None:
    _ingest(REFUSED)

    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.rejected_at is not None, "the sale was refused and nothing said so"
        assert sale.verified_at is None, "a refusal is not a credit"


def test_a_refusal_clears_a_block_rather_than_leaving_both(sold_by_hand: int) -> None:
    """Blocked means *waiting on our sign-out*. Once the buyer has refused there is nothing
    left to wait for, and a row claiming both would tell the operator to go and fix it."""
    _ingest(BLOCKED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).blocked_at is not None

    _ingest(REFUSED)
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.rejected_at is not None
        assert sale.blocked_at is None


def test_a_credit_already_read_is_not_unmade_by_a_later_refusal(sold_by_hand: int) -> None:
    """The money landed. A refusal arriving afterwards — about a re-offer of the same number,
    or the buyer tidying up — must not turn a paid sale into a refused one."""
    _ingest(CREDITED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).verified_at is not None

    _ingest(REFUSED)
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.verified_at is not None, "the credit stands"
        assert sale.rejected_at is None


def test_a_refusal_is_recorded_once(sold_by_hand: int) -> None:
    """Buyers repeat themselves. The first refusal is when it happened."""
    _ingest(REFUSED)
    with session_scope() as session:
        first = session.get(Sale, sold_by_hand).rejected_at

    _ingest(REFUSED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).rejected_at == first


def test_a_refused_sale_is_no_longer_chased(sold_by_hand: int) -> None:
    """The point of the whole change. `notifications` and `reporting` both already exclude
    rejected sales — this is the first time the exclusion can fire."""
    from app.server.services import notifications

    _ingest(REFUSED)

    with session_scope() as session:
        keys = {notice["key"] for notice in notifications.collect(session)}
        assert "sales_overdue" not in keys, "a refused sale is not overdue, it is finished"
