"""TG Lab's account search is the server's, so it reaches every account (`docs/TODO.md`, the TG Lab
review, T4).

The page loaded the first 200 accounts and filtered those in the browser: with 1,623 in stock,
1,400 numbers could not be found from TG Lab at all, whatever was typed. It now asks
``GET /accounts`` with ``q`` (a phone, a name, a username) or, for two letters, ``country``, and
pages with *Show more*. This pins the half of that the server keeps: a number far past the first
page is found by any part of it, and a country code finds that country's accounts.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account, Base
from app.server.services import inventory


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        for n in range(250):
            session.add(
                Account(
                    phone=f"52155{n:08d}",
                    country_iso="mx" if n % 2 else "co",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                    vault_path=f"accounts/{n}",
                )
            )
        session.commit()
        yield session


def test_a_number_past_the_first_page_is_found_by_any_part_of_it(session):
    rows, total = inventory.list_accounts(
        session, inventory.AccountFilter(q="00000249"), page=1, page_size=100
    )

    assert total == 1 and [a.phone for a in rows] == ["5215500000249"]


def test_a_country_code_finds_that_countrys_accounts(session):
    rows, total = inventory.list_accounts(
        session, inventory.AccountFilter(country=("mx",)), page=1, page_size=100
    )

    assert total == 125
    assert len(rows) == 100, "the first page; Show more asks for the next"
    assert {a.country_iso for a in rows} == {"mx"}
