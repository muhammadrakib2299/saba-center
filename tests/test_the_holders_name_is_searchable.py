"""The name on the account is findable, because the row stopped showing it on that promise.

§185 took the holder's name off the Inventory row — it is not chosen by anybody here, it is
not how a number is identified, and it was taking a line under every number in the table. The
column's own comment recorded what made that safe: *"It is still on the row's drawer and still
searchable — `?q=` looks at it server-side."*

It did not. `_apply` matched `phone` and `username` and nothing else, so from §185 the name was
on no list column and reachable by no search — visible only by opening an account one at a
time. And it is the wrong two fields to have picked for this stock: on the operator's own
database **158 accounts carry a first or last name and 13 carry a username**.

Names are matched case-insensitively (`ilike`). A person types a name the way they remember it,
not the way the delivery capitalised it. `phone` and `username` keep `like`: both are already
stored lowercase, and a digit has no case to fold.
"""

from __future__ import annotations

import pytest

from app.server.domain.states import Availability, CountrySource, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account

HEADERS = {"X-Requested-With": "tg-sell"}

NAMED = "34600333214"
USERNAMED = "66820937389"
ANONYMOUS = "447700900123"


def _account(session, phone: str, *, first: str = "", last: str = "", username: str = "") -> None:
    session.add(
        Account(
            phone=phone,
            availability=Availability.SELLABLE,
            liveness=Liveness.ALIVE,
            country_iso="es",
            country_source=CountrySource.E164,
            vault_path="",
            first_name=first,
            last_name=last,
            username=username,
        )
    )
    session.flush()


@pytest.fixture()
def stock(client):
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    with session_scope() as session:
        _account(session, NAMED, first="Susanne", last="Weber")
        _account(session, USERNAMED, username="tiago_t")
        _account(session, ANONYMOUS)
    return client


def _phones(client, needle: str) -> list[str]:
    response = client.get("/api/v1/accounts", params={"q": needle})
    assert response.status_code == 200, response.text
    return [row["phone"] for row in response.json()["items"]]


def test_a_first_name_finds_the_number(stock) -> None:
    """The ask, plainly. This returned nothing at all before §214."""
    assert _phones(stock, "Susanne") == [NAMED]


def test_a_last_name_finds_it_too(stock) -> None:
    """Both halves. The delivery decides which one carries the name, and they disagree."""
    assert _phones(stock, "Weber") == [NAMED]


def test_the_case_it_is_typed_in_does_not_matter(stock) -> None:
    """A name is typed as it is remembered. `ilike`, not `like`."""
    assert _phones(stock, "susanne") == [NAMED]
    assert _phones(stock, "WEBER") == [NAMED]


def test_part_of_a_name_is_enough(stock) -> None:
    """Substring, like every other term this box takes — nobody types a surname in full."""
    assert _phones(stock, "usan") == [NAMED]


def test_the_number_and_the_username_still_work(stock) -> None:
    """The half that already worked, kept honest: this must widen the search, not move it."""
    assert _phones(stock, "346003") == [NAMED]
    assert _phones(stock, "tiago") == [USERNAMED]


def test_a_name_nobody_has_matches_nothing(stock) -> None:
    """An empty result is an answer. A search that widened into matching everything would
    pass every assertion above and be worthless."""
    assert _phones(stock, "Mustermann") == []
    assert ANONYMOUS not in _phones(stock, "Susanne")
