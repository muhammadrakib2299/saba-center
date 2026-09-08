"""The Sold tab is ordered by when a number left, not by when it arrived.

Inventory carries two dates and they do not agree. `imported_at` is when a number was loaded
onto the machine; `sales.sold_at` is when it went out. Every tab defaulted to `-imported_at`,
which is right for stock waiting to sell and wrong for the one tab that is a ledger: a sale
made a minute ago drew wherever its *import* date put it. On this installation that is third
and fourth down the page, beneath numbers sold two days earlier, because a batch imported
later was sold earlier.

The fix is a sort key, not a slice of JavaScript. The sale is on another table and is joined
**after** the accounts are chosen and paged, so ordering in the browser would only reorder the
fifty rows the server had already picked — the wrong fifty as soon as there are more sold
numbers than fit a page. `SORTABLE["sold_at"]` is a correlated `max(sold_at)`, which names the
same sale the row draws, because `_sales_for` takes the newest per number too.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, CountrySource, Liveness, OfferState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, Sale

HEADERS = {"X-Requested-With": "tg-sell"}

#: Imported in one order, sold in another — which is the whole point.
FIRST_IN_LAST_OUT = "34600333214"
LAST_IN_FIRST_OUT = "66820937389"
NEVER_SOLD = "447700900123"


def _buyer(session, key: str = "tglion") -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == key))
    if buyer is None:
        buyer = Buyer(
            key=key,
            display_name="TG-LioN | API" if key == "tglion" else "TG GET",
            bot_handle="@TGLionAPI_bot" if key == "tglion" else "@tg_get2_bot",
            peer_id=7407502440 if key == "tglion" else 7407502441,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _account(session, phone: str, *, imported_hours_ago: int, sold: bool) -> None:
    session.add(
        Account(
            phone=phone,
            availability=Availability.SOLD if sold else Availability.SELLABLE,
            liveness=Liveness.DEAD if sold else Liveness.ALIVE,
            country_iso="es",
            country_source=CountrySource.E164,
            vault_path="",
            imported_at=utcnow() - timedelta(hours=imported_hours_ago),
        )
    )
    session.flush()


def _sell(session, buyer, *, phone: str, hours_ago: int) -> Sale:
    when = utcnow() - timedelta(hours=hours_ago)
    offer = Offer(
        account_phone=phone,
        buyer_id=buyer.id,
        state=OfferState.SETTLED,
        dry_run=False,
        queued_at=when,
        settled_at=when,
        price_cents=80,
    )
    session.add(offer)
    session.flush()
    sale = Sale(
        offer_id=offer.id,
        buyer_id=buyer.id,
        account_phone=phone,
        price_cents=80,
        currency="USD",
        price_source="bot_field",
        sold_at=when,
        verified_at=when,
        source="app",
    )
    session.add(sale)
    session.flush()
    return sale


@pytest.fixture()
def unlocked(client):
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture()
def two_sales(unlocked):
    """Two sold numbers whose import order is the reverse of their sale order."""
    with session_scope() as session:
        buyer = _buyer(session)
        # Imported first, sold last.
        _account(session, FIRST_IN_LAST_OUT, imported_hours_ago=72, sold=True)
        _sell(session, buyer, phone=FIRST_IN_LAST_OUT, hours_ago=1)
        # Imported last, sold first.
        _account(session, LAST_IN_FIRST_OUT, imported_hours_ago=2, sold=True)
        _sell(session, buyer, phone=LAST_IN_FIRST_OUT, hours_ago=48)
    return unlocked


def _phones(client, **params) -> list[str]:
    response = client.get("/api/v1/accounts", params=params)
    assert response.status_code == 200, response.text
    return [row["phone"] for row in response.json()["items"]]


def test_the_newest_sale_comes_first(two_sales) -> None:
    """The ask, plainly: the number sold an hour ago leads the one sold two days ago."""
    assert _phones(two_sales, availability="sold", sort="-sold_at") == [
        FIRST_IN_LAST_OUT,
        LAST_IN_FIRST_OUT,
    ]


def test_the_import_order_is_the_other_one(two_sales) -> None:
    """The old default, kept honest: it really does disagree, so the fix is not cosmetic."""
    assert _phones(two_sales, availability="sold", sort="-imported_at") == [
        LAST_IN_FIRST_OUT,
        FIRST_IN_LAST_OUT,
    ]


def test_it_sorts_the_other_way_round_too(two_sales) -> None:
    """Clicking the header twice is an ascending sort, not a cleared one."""
    assert _phones(two_sales, availability="sold", sort="sold_at") == [
        LAST_IN_FIRST_OUT,
        FIRST_IN_LAST_OUT,
    ]


def test_a_number_that_never_sold_trails_rather_than_leads(unlocked) -> None:
    """NULL is not a date. Descending, an unsold number goes last — never above a real sale.

    The key is reachable by hand on every tab through `?sort=`, so this is not hypothetical.
    """
    with session_scope() as session:
        buyer = _buyer(session)
        _account(session, NEVER_SOLD, imported_hours_ago=1, sold=False)
        _account(session, FIRST_IN_LAST_OUT, imported_hours_ago=72, sold=True)
        _sell(session, buyer, phone=FIRST_IN_LAST_OUT, hours_ago=1)

    assert _phones(unlocked, sort="-sold_at") == [FIRST_IN_LAST_OUT, NEVER_SOLD]


def test_a_resold_number_sorts_by_its_latest_sale(unlocked) -> None:
    """`max(sold_at)`, so the row sorts by the date printed in it rather than an older one.

    `_sales_for` draws the newest sale per number; if the sort read the oldest, a re-sold
    number would sit in a place its own cell contradicts.

    The re-sale goes to a *second* buyer, because §192 put one sale per number per buyer in
    the schema — which is also the only shape a real re-sale takes.
    """
    with session_scope() as session:
        buyer = _buyer(session)
        again = _buyer(session, "tg_get2")
        _account(session, FIRST_IN_LAST_OUT, imported_hours_ago=72, sold=True)
        _sell(session, buyer, phone=FIRST_IN_LAST_OUT, hours_ago=100)  # the old sale
        _sell(session, again, phone=FIRST_IN_LAST_OUT, hours_ago=1)  # the one on screen
        _account(session, LAST_IN_FIRST_OUT, imported_hours_ago=2, sold=True)
        _sell(session, buyer, phone=LAST_IN_FIRST_OUT, hours_ago=48)

    assert _phones(unlocked, availability="sold", sort="-sold_at") == [
        FIRST_IN_LAST_OUT,
        LAST_IN_FIRST_OUT,
    ]


def test_the_page_is_the_newest_sales_not_the_newest_imports(two_sales) -> None:
    """Ordering happens in SQL, before paging — the reason this is not a browser sort.

    One row per page: the first page must be the newest *sale*. A sort applied in the browser
    would have reordered a page the server chose by import date, and this is the assertion
    that fails when someone moves it there.
    """
    assert _phones(two_sales, availability="sold", sort="-sold_at", page=1, page_size=1) == [
        FIRST_IN_LAST_OUT
    ]
    assert _phones(two_sales, availability="sold", sort="-sold_at", page=2, page_size=1) == [
        LAST_IN_FIRST_OUT
    ]
