"""*Registered* and *imported* are two facts, and the list can now answer both.

Inventory drew them as one column, `Registered & imported` — two stamps stacked in a 150px
cell, sorted on the import. That column could be read but not *used*: the heading led with the
registration while the arrow ordered by the delivery, and neither half could be sorted on or
put away without taking the other with it.

Two things were missing underneath the split, and both are here rather than in the browser:

* **`register_time` was not a sortable key.** The list is server-paged, so ordering it in the
  browser reorders the fifty rows the server already chose — the wrong fifty as soon as there
  are more accounts than fit a page. It joins `SORTABLE`.
* **`reg_outcome` was not on the summary at all.** It has been on the account *drawer* since
  P1 — `registered` (a fresh signup) against `adopted` (an account that already existed and
  was taken over) — which is the wrong way round for a fact about stock: stock is chosen from
  a table. On this installation it is set on 225 accounts, every one of which also carries a
  `register_time`, so the two belong in the same cell.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.server.domain.states import Availability, CountrySource, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account

HEADERS = {"X-Requested-With": "tg-sell"}

#: Registered long ago, imported yesterday — the old number that arrived late.
OLD_AND_NEW = "34600333214"
#: Registered last week, imported a fortnight ago. The two dates disagree, which is the point.
NEW_AND_OLD = "66820937389"
#: A delivery that said nothing about where the number came from. Most of the stock here.
NO_PROVENANCE = "447700900123"


def _account(
    session,
    phone: str,
    *,
    registered_days_ago: int | None,
    imported_days_ago: int,
    outcome: str | None,
) -> None:
    session.add(
        Account(
            phone=phone,
            availability=Availability.SELLABLE,
            liveness=Liveness.ALIVE,
            country_iso="es",
            country_source=CountrySource.E164,
            vault_path="",
            imported_at=utcnow() - timedelta(days=imported_days_ago),
            register_time=(
                None
                if registered_days_ago is None
                else utcnow() - timedelta(days=registered_days_ago)
            ),
            reg_outcome=outcome,
        )
    )
    session.flush()


@pytest.fixture()
def unlocked(client):
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture()
def two_numbers(unlocked):
    """Two accounts whose registration order is the reverse of their import order."""
    with session_scope() as session:
        _account(
            session, OLD_AND_NEW, registered_days_ago=400, imported_days_ago=1, outcome="adopted"
        )
        _account(
            session, NEW_AND_OLD, registered_days_ago=7, imported_days_ago=14, outcome="registered"
        )
    return unlocked


def _rows(client, **params) -> list[dict]:
    response = client.get("/api/v1/accounts", params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _phones(client, **params) -> list[str]:
    return [row["phone"] for row in _rows(client, **params)]


def test_the_list_says_how_the_number_became_an_account(two_numbers) -> None:
    """The ask, plainly: the row can tell *adopted* from *registered* without opening it."""
    outcomes = {row["phone"]: row["reg_outcome"] for row in _rows(two_numbers)}
    assert outcomes[OLD_AND_NEW] == "adopted"
    assert outcomes[NEW_AND_OLD] == "registered"


def test_a_delivery_that_never_said_reads_as_nothing(unlocked) -> None:
    """`null`, not a guess. A row printing *unknown* for a claim nobody made is noise."""
    with session_scope() as session:
        _account(
            session, NO_PROVENANCE, registered_days_ago=None, imported_days_ago=1, outcome=None
        )

    row = _rows(unlocked)[0]
    assert row["reg_outcome"] is None
    assert row["register_time"] is None


def test_the_newest_registration_comes_first(two_numbers) -> None:
    """The column sorts on its own date — the one printed in it."""
    assert _phones(two_numbers, sort="-register_time") == [NEW_AND_OLD, OLD_AND_NEW]


def test_it_sorts_the_other_way_round_too(two_numbers) -> None:
    """Clicking the header twice is an ascending sort, not a cleared one."""
    assert _phones(two_numbers, sort="register_time") == [OLD_AND_NEW, NEW_AND_OLD]


def test_the_import_order_is_the_other_one(two_numbers) -> None:
    """Kept honest: the two dates really do disagree, so splitting them is not cosmetic."""
    assert _phones(two_numbers, sort="-imported_at") == [OLD_AND_NEW, NEW_AND_OLD]


def test_a_number_with_no_registration_date_trails_rather_than_leads(two_numbers) -> None:
    """NULL is not a date. Descending, an unknown registration goes last.

    This is not a corner: most of this inventory arrived without one, so getting it the wrong
    way round would put two thousand blank cells above every account that has an answer.
    """
    with session_scope() as session:
        _account(
            session, NO_PROVENANCE, registered_days_ago=None, imported_days_ago=0, outcome=None
        )

    assert _phones(two_numbers, sort="-register_time") == [
        NEW_AND_OLD,
        OLD_AND_NEW,
        NO_PROVENANCE,
    ]


def test_the_page_is_the_newest_registrations_not_the_newest_imports(two_numbers) -> None:
    """Ordering happens in SQL, before paging — the reason this is not a browser sort.

    One row per page: the first page must be the newest *registration*. A sort applied in the
    browser would have reordered a page the server chose by import date, and this is the
    assertion that fails when someone moves it there.
    """
    assert _phones(two_numbers, sort="-register_time", page=1, page_size=1) == [NEW_AND_OLD]
    assert _phones(two_numbers, sort="-register_time", page=2, page_size=1) == [OLD_AND_NEW]
