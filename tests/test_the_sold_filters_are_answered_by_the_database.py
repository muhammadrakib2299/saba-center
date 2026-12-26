"""The Sold filters are answered by the database, not by reading every sale (D264).

*Sold to*, *sold by*, the sale's status and the dates it was sold between all ask about an
account's **newest** sale. They were answered by reading every sale there is into the
program, keeping the newest of each number, and then naming every number that matched in
the question about accounts. Two things followed:

* past 32,766 matching numbers the question had more names in it than the database takes,
  and the Sold tab answered with an error;
* the panel of filters asks the question a dozen times for one visit, so one visit read
  every sale a dozen times.

The filters are now one clause the database answers for each account. Held here: the clause
keeps what the reading kept (the old reading is below, as the reference), it works past the
ceiling, and it never reads the sales through once for each account.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    _schema,  # noqa: F401 — the fixture
    a_database_that_takes_few_names,
    buyers_and_prices,
)

from app.server.domain.states import Availability, OfferState, SellerRole
from app.server.infra.db import get_engine, session_scope
from app.server.infra.models import Account, Buyer, Offer, Sale, SellerAccount
from app.server.services import inventory, sellers
from app.server.services.inventory import AccountFilter

DAY_ONE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def _as_it_was(session, flt: AccountFilter) -> set[str] | None:
    """The reading the clause replaces, word for word: every sale, the newest of each number."""
    rows = session.execute(
        select(
            Sale.account_phone,
            Sale.sold_at,
            Sale.verified_at,
            Sale.rejected_at,
            Sale.blocked_at,
            Buyer.key,
            Offer.signed_out,
            SellerAccount.label,
            SellerAccount.username,
            SellerAccount.phone,
        )
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .outerjoin(Offer, Offer.id == Sale.offer_id)
        .outerjoin(SellerAccount, SellerAccount.id == Offer.seller_account_id)
        .order_by(Sale.sold_at.desc())
    ).all()
    latest: dict[str, Any] = {}
    for row in rows:
        if row.account_phone not in latest:
            latest[row.account_phone] = row

    want_buyers = {b.lower() for b in flt.sold_to}
    want_sellers = {s.lower() for s in flt.sold_by}
    want_status = {s.lower() for s in flt.sale_status}
    matched: set[str] = set()
    for phone, row in latest.items():
        if want_buyers and (row.key or "").lower() not in want_buyers:
            continue
        if want_sellers:
            seller_name = (sellers.display_name(row.label, row.username, row.phone) or "").lower()
            if seller_name not in want_sellers and (row.phone or "").lower() not in want_sellers:
                continue
        if want_status:
            if row.rejected_at is not None:
                status = "refused"
            elif row.blocked_at is not None:
                status = "blocked"
            elif row.verified_at is not None:
                status = "verified"
            else:
                status = "waiting"
            unsigned = row.signed_out is False
            if status not in want_status and not ("unsigned_out" in want_status and unsigned):
                continue
        sold_at = row.sold_at
        if sold_at is not None and sold_at.tzinfo is None:
            sold_at = sold_at.replace(tzinfo=UTC)
        if flt.sold_from is not None and (sold_at is None or sold_at < flt.sold_from):
            continue
        if flt.sold_to_date is not None and (sold_at is None or sold_at > flt.sold_to_date):
            continue
        matched.add(phone)
    return matched


def sales_of_every_sort(count: int = 120) -> None:
    """``count`` sold numbers whose sales differ in everything a Sold filter reads.

    Three of the operator's accounts sell: one with a label, one with only a @name, one with
    neither (so it is called by its masked number). Some sales have no offer behind them, some
    an offer nobody is named on. Every fifth number was sold twice, to the other buyer later,
    and the later sale is the one that counts.
    """
    with session_scope() as session:
        lion, get = buyers_and_prices(session)
        named = SellerAccount(
            phone="15550000001", label="Main desk", authorized=True, role=SellerRole.BOTH
        )
        at_name = SellerAccount(
            phone="15550000002", username="second_desk", authorized=True, role=SellerRole.BOTH
        )
        bare = SellerAccount(phone="15550000003", authorized=True, role=SellerRole.BOTH)
        session.add_all([named, at_name, bare])
        session.flush()
        desks = [named.id, at_name.id, bare.id, None]

        for index in range(count):
            phone = f"1444{index:07d}"
            account = Account(
                phone=phone,
                vault_path=f"vault/{phone}",
                availability=Availability.SOLD,
                # one in eleven was deleted since: no filter may bring it back
                deleted_at=DAY_ONE if index % 11 == 5 else None,
            )
            session.add(account)
            session.flush()

            def sale(buyer: int, at: datetime, number: int, account=account, phone=phone) -> None:
                offer_id = None
                if number % 5:  # four in five have an offer behind them
                    offer = Offer(
                        account_id=account.id,
                        account_phone=phone,
                        buyer_id=buyer,
                        dry_run=False,
                        state=OfferState.SETTLED,
                        seller_account_id=desks[number % 4],
                        signed_out=number % 3 != 0,
                    )
                    session.add(offer)
                    session.flush()
                    offer_id = offer.id
                session.add(
                    Sale(
                        offer_id=offer_id,
                        buyer_id=buyer,
                        account_phone=phone,
                        price_cents=90,
                        sold_at=at,
                        verified_at=at if number % 4 == 1 else None,
                        rejected_at=at if number % 4 == 2 else None,
                        blocked_at=at if number % 4 == 3 else None,
                    )
                )

            first = DAY_ONE + timedelta(hours=7 * index)
            sale(lion if index % 2 else get, first, index)
            if index % 5 == 0:  # sold again later, to the other buyer, with another outcome
                sale(get if index % 2 else lion, first + timedelta(days=2), index + 1)


FILTERS = [
    AccountFilter(sold_to=("lion",)),
    AccountFilter(sold_to=("LION", "get")),
    AccountFilter(sold_to=("nobody",)),
    AccountFilter(sold_by=("Main desk",)),
    AccountFilter(sold_by=("second_desk",)),
    AccountFilter(sold_by=("15550000003",)),
    AccountFilter(sold_by=("main desk", "15550000002")),
    AccountFilter(sold_by=("",)),
    AccountFilter(sold_by=("nobody",)),
    AccountFilter(sale_status=("verified",)),
    AccountFilter(sale_status=("waiting",)),
    AccountFilter(sale_status=("refused", "blocked")),
    AccountFilter(sale_status=("unsigned_out",)),
    AccountFilter(sale_status=("verified", "unsigned_out")),
    AccountFilter(sold_from=DAY_ONE + timedelta(days=9)),
    AccountFilter(sold_to_date=DAY_ONE + timedelta(days=9)),
    AccountFilter(sold_from=DAY_ONE + timedelta(days=5), sold_to_date=DAY_ONE + timedelta(days=20)),
    AccountFilter(sold_to=("get",), sale_status=("waiting",), sold_by=("Main desk",)),
    AccountFilter(
        sold_to=("lion",), sale_status=("blocked",), sold_from=DAY_ONE + timedelta(days=3)
    ),
]


def _name(flt: AccountFilter) -> str:
    said = {
        "to": flt.sold_to,
        "by": flt.sold_by,
        "status": flt.sale_status,
        "from": flt.sold_from and flt.sold_from.day,
        "until": flt.sold_to_date and flt.sold_to_date.day,
    }
    return " ".join(f"{key}={value}" for key, value in said.items() if value) or "by=('',)"


@pytest.mark.parametrize("flt", FILTERS, ids=_name)
def test_a_sold_filter_keeps_what_reading_every_sale_kept(flt):
    sales_of_every_sort()
    with session_scope() as session:
        here = set(session.scalars(select(Account.phone).where(Account.deleted_at.is_(None))))
        expected = here & (_as_it_was(session, flt) or set())
        kept = set(session.scalars(inventory._apply(select(Account.phone), flt, session=session)))
    assert kept == expected
    if "nobody" not in (*flt.sold_to, *flt.sold_by):
        assert expected, "the premise: the filter keeps something"


def test_the_panel_counts_the_newest_sale_of_each_number():
    """And so does the panel: its Sold counts are of the sale the filters ask about."""
    sales_of_every_sort()
    with session_scope() as session:
        between = AccountFilter(
            sold_from=DAY_ONE + timedelta(days=5), sold_to_date=DAY_ONE + timedelta(days=20)
        )
        facets = inventory.facets(session, between)
        here = set(session.scalars(select(Account.phone).where(Account.deleted_at.is_(None))))
        for status in ("verified", "waiting", "refused", "blocked", "unsigned_out"):
            asked = AccountFilter(
                sale_status=(status,),
                sold_from=between.sold_from,
                sold_to_date=between.sold_to_date,
            )
            expected = len(here & (_as_it_was(session, asked) or set()))
            said = {o["value"]: o["count"] for o in facets["sale_status"]}.get(status, 0)
            assert said == expected, status


def test_more_sold_numbers_match_than_one_question_can_name():
    with session_scope() as session:
        lion, _get = buyers_and_prices(session)
        for index in range(1100):
            phone = f"1445{index:07d}"
            session.add(
                Account(phone=phone, vault_path=f"vault/{phone}", availability=Availability.SOLD)
            )
            session.add(
                Sale(
                    buyer_id=lion,
                    account_phone=phone,
                    price_cents=90,
                    sold_at=DAY_ONE,
                    verified_at=DAY_ONE if index % 100 else None,
                )
            )

    verified = AccountFilter(sale_status=("verified",), sold_from=DAY_ONE - timedelta(days=1))
    with a_database_that_takes_few_names(999), session_scope() as session:
        _rows, total = inventory.list_accounts(session, verified, page_size=50)
        facets = inventory.facets(session, verified)
    assert total == 1089
    # Each Sold menu is counted under the other Sold choices and not under its own, so that a
    # choice not yet made shows what making it would keep. It counted 1,100 for the buyer until
    # 2026-12-26, over a list of 1,089.
    assert {o["value"]: o["count"] for o in facets["sold_to"]} == {"lion": 1089}
    assert {o["value"]: o["count"] for o in facets["sale_status"]} == {
        "verified": 1089,
        "waiting": 11,
    }


def test_no_sold_filter_reads_the_sales_through_for_each_account():
    """What a count of questions cannot show: how each one is answered (D264, lessons §58).

    A search inside a question that is asked again for every account must be by an index. A
    walk through the whole table there is the table read once for each account: 40,000 sold
    numbers would be 1,600,000,000 rows looked at for one page.
    """
    sales_of_every_sort(30)
    asked: list[tuple] = []

    def note(_connection, _cursor, statement, parameters, _context, _many) -> None:
        if "sales" in statement:
            asked.append((statement, parameters))

    everything = AccountFilter(
        sold_to=("lion",),
        sold_by=("Main desk",),
        sale_status=("verified", "unsigned_out"),
        sold_from=DAY_ONE,
        sold_to_date=DAY_ONE + timedelta(days=90),
    )
    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        with session_scope() as session:
            inventory.list_accounts(session, everything, page_size=50)
            inventory.facets(session, everything)
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)

    assert asked, "the premise: the filters ask about sales"
    with get_engine().connect() as connection:
        for statement, parameters in asked:
            plan = connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters).all()
            parent = {row[0]: row[1] for row in plan}
            said = {row[0]: str(row[3]) for row in plan}

            def asked_again(node: int, parent=parent, said=said) -> bool:
                """Is this step inside a question the database asks once for each row?"""
                while node:
                    if "CORRELATED" in said.get(node, ""):
                        return True
                    node = parent.get(node, 0)
                return False

            for node, words in said.items():
                if words.startswith("SCAN") and asked_again(node):
                    raise AssertionError(
                        f"{words!r} for each row, in:\n" + "\n".join(said.values())
                    )
