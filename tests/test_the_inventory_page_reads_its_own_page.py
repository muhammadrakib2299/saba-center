"""The Inventory page reads the page it shows, not the inventory behind it (D264).

After the owner's import of 40,000 pairs the page stopped answering. Besides the header's
count (``tests/test_a_large_inventory_is_counted_by_groups.py``), three more of its requests
read everything to show a little:

* the list fetched **every exit** on each request to name the fifty on the page;
* the *Ready* tab and the blocker filter built **every matching account** to keep one page;
* the filter panel built **every sellable account** to count seven blockers.

Each is held here twice over: the answer is what the per-account checks say, and the work
does not grow with the inventory.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import event, func, select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    Questions,
    _schema,  # noqa: F401 — the fixture
    buyers_and_prices,
    inventory_of,
)

from app.server.api.routes import accounts as routes
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy
from app.server.services import inventory, readiness
from app.server.services.inventory import AccountFilter


class Built:
    """How many rows of one table were made into objects."""

    def __init__(self, model) -> None:
        self.model = model
        self.count = 0

    def _note(self, _target, _context) -> None:
        self.count += 1

    def __enter__(self) -> Built:
        event.listen(self.model, "load", self._note)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(self.model, "load", self._note)


def a_delivery_of_alike_numbers(count: int) -> None:
    """``count`` ready numbers with an exit each — what one import leaves behind."""
    now = utcnow()
    with session_scope() as session:
        for index in range(count):
            proxy = Proxy(kind="socks5", host="127.0.0.3", port=40000 + index, health="ok")
            session.add(proxy)
            session.flush()
            phone = f"1888{index:07d}"
            session.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                    verify_result="alive",
                    last_verified_at=now,
                    api_id=6,
                    api_hash_enc=b"hash",
                    proxy_id=proxy.id,
                    other_sessions=0,
                    country_iso="us" if index % 3 else "de",
                    imported_at=now - timedelta(seconds=index),
                )
            )


def _reference(session, flt: AccountFilter, sort: str = "-imported_at") -> list[int]:
    """What the page must show: every account through the checks, kept or not, in order."""
    descending = sort.startswith("-")
    column = inventory.SORTABLE[sort.lstrip("-")]
    rows = list(
        session.scalars(
            inventory._apply(select(Account), flt, session=session).order_by(
                column.desc() if descending else column.asc(), Account.id.desc()
            )
        )
    )
    verdicts = readiness.evaluate(session, rows)
    wanted = {tag.lower() for tag in flt.blocker}
    kept: list[int] = []
    for row in rows:
        ready, blocker = verdicts[row.id]
        if flt.ready is not None and ready is not flt.ready:
            continue
        if wanted and ("ready" if ready else (blocker or "not_sellable")) not in wanted:
            continue
        kept.append(row.id)
    return kept


FILTERS = [
    AccountFilter(ready=True),
    AccountFilter(ready=False),
    AccountFilter(blocker=("exit",)),
    AccountFilter(blocker=("ready", "buyer")),
    AccountFilter(blocker=("not_sellable", "alive")),
    AccountFilter(ready=True, country=("us",)),
    AccountFilter(ready=False, blocker=("twofa", "twofa_held"), availability=("sellable",)),
]


@pytest.mark.parametrize("flt", FILTERS, ids=lambda f: f"ready={f.ready} blocker={f.blocker}")
def test_the_ready_tab_shows_what_the_checks_say(flt):
    inventory_of(400)
    with session_scope() as session:
        expected = _reference(session, flt)
        assert expected, "the inventory has nothing for this filter, so it tests nothing"
        for page in (1, 2):
            rows, total = inventory.list_accounts(session, flt, page=page, page_size=30)
            assert total == len(expected)
            assert [row.id for row in rows] == expected[(page - 1) * 30 : page * 30]
        by_phone, _ = inventory.list_accounts(session, flt, page=1, page_size=30, sort="phone")
        assert [row.id for row in by_phone] == _reference(session, flt, "phone")[:30]


def test_the_ready_tab_builds_its_page_and_not_the_inventory():
    with session_scope() as session:
        buyers_and_prices(session)
    a_delivery_of_alike_numbers(600)

    with session_scope() as session, Built(Account) as accounts:
        rows, total = inventory.list_accounts(
            session, AccountFilter(ready=True), page=1, page_size=25
        )

    assert (len(rows), total) == (25, 600)
    # The page, and one account of each kind (two countries here) for the checks.
    assert accounts.count < 60, accounts.count


def test_the_blocker_counts_are_what_the_checks_say():
    inventory_of(400)
    with session_scope() as session:
        sellable = list(
            session.scalars(
                select(Account).where(
                    Account.deleted_at.is_(None), Account.availability == Availability.SELLABLE
                )
            )
        )
        expected: dict[str, int] = {}
        for ready, blocker in readiness.evaluate(session, sellable).values():
            tag = "ready" if ready else (blocker or "not_sellable")
            expected[tag] = expected.get(tag, 0) + 1
        counted = {
            option["value"]: option["count"]
            for option in inventory.facets(session, AccountFilter())["blockers"]
        }

    assert counted == expected
    assert len(counted) >= 8, counted  # the inventory reaches the branches


def test_the_filter_panel_and_the_header_do_not_build_the_inventory():
    with session_scope() as session:
        buyers_and_prices(session)
    a_delivery_of_alike_numbers(600)

    with session_scope() as session, Built(Account) as accounts, Questions() as asked:
        facets = inventory.facets(session, AccountFilter())
        stats = inventory.stats(session)

    assert stats["ready"] == 600
    assert {o["value"]: o["count"] for o in facets["blockers"]} == {"ready": 600}
    assert accounts.count < 60, accounts.count
    assert asked.count < 80, asked.count


def test_a_page_asks_for_its_own_exits():
    with session_scope() as session:
        buyers_and_prices(session)
    a_delivery_of_alike_numbers(300)

    with session_scope() as session, Built(Proxy) as exits:
        page = routes.list_accounts(session=session, _="test", page_size=20)

    assert len(page.items) == 20
    assert all(item.proxy_host == "127.0.0.3" for item in page.items)
    assert all(item.proxy_health == "ok" for item in page.items)
    # Every exit of the inventory was built to name twenty of them. The page's own are read
    # twice — once to name them on the rows, once by the checks — and no other.
    assert exits.count <= 2 * 20, exits.count


# --- the exits in the filter panel, and the filter by provider --------------------------------
HOSTS = ("gate.kookeey.info", "gate.nodemaven.com", "198.51.100.7")


def exits_of_every_sort(count: int) -> None:
    """``count`` accounts whose exits differ in health and in whose they are; some have none."""
    now = utcnow()
    healths = ("ok", "ok", "degraded", "dead", "unknown", None)
    with session_scope() as session:
        for index in range(count):
            proxy_id = None
            if index % 7:
                proxy = Proxy(
                    kind="socks5",
                    host=HOSTS[index % len(HOSTS)],
                    port=20000 + index,
                    health=healths[index % len(healths)],
                )
                session.add(proxy)
                session.flush()
                proxy_id = proxy.id
            phone = f"1777{index:07d}"
            session.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    availability=Availability.SELLABLE if index % 4 else Availability.UNVERIFIED,
                    liveness=Liveness.ALIVE,
                    proxy_id=proxy_id,
                    country_iso="us" if index % 5 else "de",
                    imported_at=now - timedelta(seconds=index),
                )
            )


def _exits_one_by_one(session, flt: AccountFilter) -> tuple[dict[str, int], dict[str, int]]:
    """The panel's two counts, taken from each account's own exit."""
    from app.server.services import proxies as proxy_service

    health: dict[str, int] = {}
    provider: dict[str, int] = {}
    for account in session.scalars(inventory._apply(select(Account), flt, session=session)):
        exit_ = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        if exit_ is None:
            state = owner = "none"
        else:
            state = exit_.health or "unknown"
            owner = (proxy_service.provider_of(exit_.host) or "other").lower()
        health[state] = health.get(state, 0) + 1
        provider[owner] = provider.get(owner, 0) + 1
    return health, provider


@pytest.mark.parametrize(
    "flt",
    [AccountFilter(), AccountFilter(availability=("sellable",)), AccountFilter(country=("us",))],
    ids=["everything", "sellable", "one country"],
)
def test_the_panel_counts_exits_as_each_exit_says(flt):
    exits_of_every_sort(210)
    with session_scope() as session:
        health, provider = _exits_one_by_one(session, flt)
        facets = inventory.facets(session, flt)

    assert {o["value"]: o["count"] for o in facets["proxy_health"]} == health
    assert {o["value"]: o["count"] for o in facets["proxy_providers"]} == provider
    if flt == AccountFilter():
        assert set(health) == {"ok", "degraded", "dead", "unknown", "none"}
        assert set(provider) == {"kookeey", "nodemaven", "other", "none"}


def test_the_panel_names_a_host_once_however_many_exits_are_on_it(monkeypatch):
    from app.server.services import proxies as proxy_service

    exits_of_every_sort(420)
    asked: list[str | None] = []
    real = proxy_service.provider_of

    def provider_of(host):
        asked.append(host)
        return real(host)

    monkeypatch.setattr(proxy_service, "provider_of", provider_of)
    with session_scope() as session:
        inventory.facets(session, AccountFilter())
        rows, total = inventory.list_accounts(
            session, AccountFilter(proxy_provider=("kookeey",)), page=1, page_size=10
        )

    assert total == 120 and len(rows) == 10
    # Three hosts carry three hundred and sixty exits. Each exit was named by itself.
    assert len(asked) <= 4 * len(HOSTS), len(asked)


@pytest.mark.parametrize(
    "wanted", [("kookeey",), ("other",), ("nodemaven", "none"), ("other", "kookeey"), ("none",)]
)
def test_the_filter_by_provider_keeps_what_each_exit_says(wanted):
    from app.server.services import proxies as proxy_service

    exits_of_every_sort(210)
    with session_scope() as session:
        expected = []
        for account in session.scalars(select(Account).order_by(Account.id)):
            exit_ = session.get(Proxy, account.proxy_id) if account.proxy_id else None
            owner = "none" if exit_ is None else proxy_service.provider_of(exit_.host)
            if owner in wanted:
                expected.append(account.id)
        _rows, total = inventory.list_accounts(
            session, AccountFilter(proxy_provider=wanted), page=1, page_size=5
        )
        kept = sorted(
            session.scalars(
                inventory._apply(
                    select(Account.id), AccountFilter(proxy_provider=wanted), session=session
                )
            )
        )

    assert expected and kept == expected
    assert total == len(expected)


def test_a_provider_with_more_exits_than_one_question_can_name_is_still_filtered():
    from test_a_large_inventory_is_counted_by_groups import a_database_that_takes_few_names

    exits_of_every_sort(2100)
    wanted = AccountFilter(proxy_provider=("kookeey", "other"))
    with session_scope() as session:
        expected = session.scalar(
            select(func.count(Account.id))
            .join(Proxy, Proxy.id == Account.proxy_id)
            .where(Proxy.host.in_([HOSTS[0], HOSTS[2]]))
        )
    assert expected > 999  # more exits than the lowered ceiling lets one question name

    with a_database_that_takes_few_names(999), session_scope() as session:
        _rows, total = inventory.list_accounts(session, wanted, page=1, page_size=5)
        facets = inventory.facets(session, wanted)

    assert total == expected
    assert sum(o["count"] for o in facets["availabilities"]) == expected


def test_the_panel_counts_sales_of_more_sold_numbers_than_one_question_can_name():
    """Every sold number was named in the question about their sales (D264)."""
    from test_a_large_inventory_is_counted_by_groups import a_database_that_takes_few_names

    from app.server.infra.models import Sale

    now = utcnow()
    with session_scope() as session:
        lion, get = buyers_and_prices(session)
        for index in range(1100):
            phone = f"1333{index:07d}"
            session.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    availability=Availability.SOLD,
                    liveness=Liveness.ALIVE,
                    imported_at=now,
                )
            )
            session.add(
                Sale(
                    buyer_id=lion if index % 4 else get,
                    account_phone=phone,
                    price_cents=90,
                    sold_at=now - timedelta(days=1),
                    verified_at=now if index % 2 else None,
                )
            )

    with session_scope() as session:
        expected = inventory.facets(session, AccountFilter())
    with a_database_that_takes_few_names(999), session_scope() as session:
        facets = inventory.facets(session, AccountFilter())

    assert {o["value"]: o["count"] for o in facets["sold_to"]} == {"lion": 825, "get": 275}
    assert {o["value"]: o["count"] for o in facets["sale_status"]} == {
        "verified": 550,
        "waiting": 550,
    }
    assert facets["sold_to"] == expected["sold_to"]
