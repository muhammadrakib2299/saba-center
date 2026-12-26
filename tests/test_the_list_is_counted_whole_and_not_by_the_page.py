"""What Inventory filters, sorts, counts and adds up is the whole list, not the page in hand.

``todo.md`` §53, 9, 11 and 12, seen on a made-up inventory on 2026-12-26:

* *Worth* was filtered, sorted and added up in the browser, over the fifty rows it held: *No row
  matches* while nine matched on page 3, and a total that changed with the page (50, then 31; 85
  was right). *Account*, *Buyer*, *Verified* and *Window* on the Sold tab sorted one page too.
* The numbers beside the filters left the readiness filter out: France said 6 and the list had
  none. On the Sold tab the buyer, the seller and the payment left each other out.
* A sale marked paid by hand, after the buyer had said *wait*, was filed under *Blocked by buyer*:
  the filter asked *blocked* before *verified*, the row the other way round. And sorted by *Paid*
  the list left the corrections out: $0.90, $0.70, $0.80.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.server.domain.states import Availability, Capacity, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    BuyerCountryPrice,
    Offer,
    Proxy,
    Sale,
    SaleAdjustment,
    SellerAccount,
)
from app.server.services import app_settings, inventory
from app.server.services.inventory import AccountFilter

#: Country → how many: Germany pays most, Mexico's price is old, Peru has none.
STOCK = {"de": 9, "us": 40, "mx": 7, "pe": 5}


@pytest.fixture
def session():
    from app.server.schema import ensure_schema

    ensure_schema()
    app_settings.reset_cache()
    with session_scope() as opened:
        yield opened
    app_settings.reset_cache()


def _buyers(session) -> dict[str, int]:
    lion = Buyer(key="lion", display_name="TG-LioN | API", short_name="Lion", active=True)
    get = Buyer(key="get", display_name="Get", active=True)
    gone = Buyer(key="gone", display_name="Gone", active=False)
    lion.bot_handle, get.bot_handle, gone.bot_handle = "@lion_bot", "@get_bot", "@gone_bot"
    session.add_all([lion, get, gone])
    session.flush()
    return {"lion": lion.id, "get": get.id, "gone": gone.id}


def _stock(session) -> None:
    ids, now = _buyers(session), utcnow()
    for buyer, iso, cents, age, capacity in (
        ("lion", "de", 160, 0, Capacity.OPEN),
        ("get", "de", 160, 0, Capacity.OPEN),
        ("lion", "us", 90, 0, Capacity.OPEN),
        ("get", "us", 300, 0, Capacity.FULL),  # full: not what the number is worth
        ("gone", "us", 500, 0, Capacity.OPEN),  # nor a buyer that is switched off
        ("lion", "mx", 70, 7, Capacity.OPEN),
    ):
        session.add(
            BuyerCountryPrice(
                buyer_id=ids[buyer],
                country_iso=iso,
                price_cents=cents,
                observed_at=now - timedelta(hours=age),
                capacity=capacity,
            )
        )
    exit_ = Proxy(kind="socks5", host="127.0.0.1", port=20000, health="ok")
    session.add(exit_)
    session.flush()
    at = 0
    for iso, count in STOCK.items():
        for index in range(count):
            at += 1
            session.add(
                Account(
                    phone=f"1555{at:07d}",
                    vault_path=f"vault/{at}",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE if index % 2 else Liveness.UNKNOWN,
                    verify_result="alive",
                    last_verified_at=now,
                    api_id=6,
                    api_hash_enc=b"hash",
                    proxy_id=exit_.id,
                    other_sessions=0,
                    country_iso=iso,
                    imported_at=now - timedelta(seconds=at),
                )
            )
    session.flush()


def _list(session, flt=None, **kw):
    return inventory.list_accounts(session, flt or AccountFilter(), page_size=5, **kw)


def _menu(session, axis: str, flt=None) -> dict[str, int]:
    found = inventory.facets(session, flt or AccountFilter())[axis]
    return {item["value"]: item["count"] for item in found}


# ------------------------------------------------------------------------------------ worth


@pytest.mark.parametrize(
    ("wanted", "countries"),
    [
        (("tier_high",), {"de"}),
        (("tier_mid",), {"us"}),
        (("tier_low",), set()),
        (("tier_stale",), {"mx"}),
        (("tier_unpriced",), {"pe"}),
        (("get",), {"de"}),
        (("lion",), {"de", "us"}),
        (("Lion",), {"de", "us"}),  # an address saved before 2026-12-26 has the name in it
        (("tier_unpriced", "tier_high"), {"de", "pe"}),
    ],
)
def test_worth_is_filtered_over_the_whole_list(session, wanted, countries):
    _stock(session)
    rows, total = _list(session, AccountFilter(worth=wanted))
    assert total == sum(STOCK[iso] for iso in countries)
    assert {row.country_iso for row in rows} <= countries


def test_the_worth_menu_counts_what_the_filter_then_finds(session):
    _stock(session)
    menu = _menu(session, "worth", AccountFilter(country=("de", "us", "pe")))
    assert menu == {"tier_high": 9, "tier_mid": 40, "tier_unpriced": 5, "get": 9, "lion": 49}
    for value, count in menu.items():
        flt = AccountFilter(country=("de", "us", "pe"), worth=(value,))
        assert _list(session, flt)[1] == count, value


def test_worth_is_sorted_over_the_whole_list(session):
    _stock(session)
    rows, _ = _list(session, sort="-worth")
    assert {row.country_iso for row in rows} == {"de"}
    rows, _ = _list(session, sort="worth")
    assert {row.country_iso for row in rows} <= {"mx", "pe"}


def test_the_totals_do_not_change_with_the_page(session):
    _stock(session)
    said = inventory.facets(session, AccountFilter())
    assert said["worth_cents"] == 9 * 160 + 40 * 90
    assert said["worth_stale_count"] == 7
    assert said["ready_count"] == _list(session, AccountFilter(ready=True))[1] == 4 + 20
    germany = inventory.facets(session, AccountFilter(country=("de",)))
    assert (germany["worth_cents"], germany["ready_count"]) == (9 * 160, 4)
    blocked = inventory.facets(session, AccountFilter(blocker=("alive",)))
    assert blocked["ready_count"] == 0 and blocked["total"] == 5 + 20 + 4 + 3


# --------------------------------------------------------- the menus and the readiness filter


def test_every_menu_counts_under_the_readiness_filter(session):
    _stock(session)
    flt = AccountFilter(ready=True)
    said = inventory.facets(session, flt)
    ready = _list(session, flt)[1]
    countries = {c["value"]: c["count"] for c in said["countries"]}
    assert (countries.get("de"), countries.get("us"), countries.get("pe")) == (4, 20, None)
    for axis in ("liveness", "twofa", "proxy_health", "proxy_providers", "reg_outcomes"):
        assert sum(item["count"] for item in said[axis]) == ready, axis
    assert said["fresh_count"] + said["stale_count"] == ready
    assert said["with_notes_count"] + said["without_notes_count"] == ready
    # The readiness menu itself still offers the others: that is how a second one is added.
    assert {b["value"] for b in said["blockers"]} == {"ready", "alive", "buyer"}


# --------------------------------------------------------------------------------- the Sold tab


def _sold(session) -> None:
    ids, now = _buyers(session), utcnow()
    mine = SellerAccount(phone="15550000001", label="Mine")
    other = SellerAccount(phone="15550000002", label="Other")
    session.add_all([mine, other])
    session.flush()
    rows = [
        # name, buyer, seller, quoted, booked, correction, state, hours left
        ("a", "lion", mine, 100, 90, 0, {"verified_at": now}, 1),
        ("b", "lion", other, 90, 90, -20, {"verified_at": now, "blocked_at": now}, 1),
        ("c", "get", mine, 80, 80, 0, {"blocked_at": now}, 1),
        ("d", "get", other, None, 60, 100, {}, 2),
        ("e", "get", mine, 160, 160, 0, {}, -2),
        ("f", "lion", mine, 160, 160, 0, {"rejected_at": now}, 1),
        ("g", "lion", mine, 160, 0, 0, {}, None),
    ]
    for index, (name, buyer, seller, quoted, booked, change, state, left) in enumerate(rows):
        account = Account(
            phone=f"1777{index:07d}",
            vault_path=f"vault/{name}",
            first_name=name,
            availability=Availability.SOLD,
            liveness=Liveness.ALIVE,
            imported_at=now,
        )
        session.add(account)
        session.flush()
        offer = Offer(
            account_id=account.id,
            account_phone=account.phone,
            buyer_id=ids[buyer],
            seller_account_id=seller.id,
            signed_out=True,
        )
        session.add(offer)
        session.flush()
        sale = Sale(
            offer_id=offer.id,
            buyer_id=ids[buyer],
            account_phone=account.phone,
            price_cents=booked,
            quoted_price_cents=quoted,
            price_source="unstated" if name == "g" else "bot_field",
            sold_at=now - timedelta(minutes=index),
            verification_deadline_at=None if left is None else now + timedelta(hours=left),
            **state,
        )
        session.add(sale)
        session.flush()
        if change:
            session.add(SaleAdjustment(sale_id=sale.id, delta_cents=change, reason="test"))
    session.flush()


SOLD = {"availability": ("sold",)}


def _names(session, sort: str = "sold_at", **flt) -> str:
    rows, _ = inventory.list_accounts(session, AccountFilter(**SOLD, **flt), sort=sort)
    return "".join(row.first_name for row in rows)


def test_a_sale_paid_after_the_buyer_said_wait_is_paid(session):
    _sold(session)
    assert sorted(_names(session, sale_status=("verified",))) == ["a", "b"]
    assert _names(session, sale_status=("blocked",)) == "c"
    menu = _menu(session, "sale_status", AccountFilter(**SOLD))
    assert menu == {"verified": 2, "blocked": 1, "refused": 1, "waiting": 3}


def test_sorted_by_paid_it_counts_the_corrections(session):
    _sold(session)
    # d, e and f 160, a 90, c 80, b 90 - 20, and g, for which nothing was said
    order = _names(session, sort="-sold_price")
    assert set(order[:3]) == set("def") and order[3:] == "acbg"


def test_the_sold_tab_sorts_the_whole_list_by_its_other_headings(session):
    _sold(session)
    assert set(_names(session, sort="sold_to")[:3]) == set("cde"), "Get before Lion"
    assert set(_names(session, sort="sold_by")[-2:]) == set("bd"), "Mine before Other"
    assert _names(session, sort="sold_paid")[0] == "c", "blocked is the first of the words"
    # The window that ends first; a paid sale and one with no window have nothing to wait for.
    assert _names(session, sort="sold_window")[0] == "e"
    assert set(_names(session, sort="sold_window")[-3:]) == set("abg")


@pytest.mark.parametrize(
    ("axis", "value", "names"),
    [
        ("sold_quoted", "high", "efg"),
        ("sold_quoted", "mid", "abc"),
        ("sold_quoted", "unquoted", "d"),
        ("sold_price", "high", "def"),
        ("sold_price", "low", "b"),
        ("sold_price", "unpriced", "g"),
        ("sold_price", "underquote", "ab"),
        ("sold_window", "closed", "abcf"),
        ("sold_window", "open", "d"),
        ("sold_window", "overdue", "e"),
        ("sold_window", "nowindow", "g"),
    ],
)
def test_the_other_sale_filters_are_the_server_s_too(session, axis, value, names):
    _sold(session)
    assert "".join(sorted(_names(session, **{axis: (value,)}))) == names
    assert _menu(session, axis, AccountFilter(**SOLD))[value] == len(names)


def test_the_sale_menus_count_under_each_other(session):
    _sold(session)
    lion = AccountFilter(**SOLD, sold_to=("lion",))
    assert _menu(session, "sale_status", lion) == {"verified": 2, "refused": 1, "waiting": 1}
    assert _menu(session, "sold_by", lion) == {"Mine": 3, "Other": 1}
    # Its own menu still offers the other buyer.
    assert _menu(session, "sold_to", lion) == {"lion": 4, "get": 3}


def test_the_sold_totals_are_the_whole_tab_s(session):
    _sold(session)
    said = inventory.facets(session, AccountFilter(**SOLD))
    assert said["quoted_cents"] == 100 + 90 + 80 + 0 + 160 + 160 + 160
    # A refused sale is no money; a correction is.
    assert said["paid_cents"] == 90 + 70 + 80 + 160 + 160
    lion = inventory.facets(session, AccountFilter(**SOLD, sold_to=("lion",)))
    assert lion["paid_cents"] == 90 + 70
