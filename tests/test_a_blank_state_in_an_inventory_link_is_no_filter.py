"""A blank or unknown state in an inventory link is not a crash (2026-11-18).

Seen on the operator's PC: ``/inventory?availability=&q=416`` — a hand-typed link — sent an empty
``availability`` to ``GET /accounts``. It reached the database as ``''``, which is not one of the
states, and failed there: a 500 every twenty seconds while the page re-asked, shown as *"Inventory
could not be loaded"*. ``liveness`` and ``disposition`` took the same road. A blank is now no
filter at all, and a value that is not a state is a 422 that names the ones that are.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.api.routes.accounts import _filter
from app.server.domain.errors import ValidationError
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account, Base
from app.server.services import inventory


def _flt(**given):
    args = {
        "availability": None,
        "liveness": None,
        "country": None,
        "q": None,
        "stale": None,
        "has_2fa": None,
        "import_id": None,
        "country_ambiguous": None,
    }
    args.update(given)
    return _filter(**args)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        for n, availability in enumerate((Availability.SELLABLE, Availability.SOLD)):
            session.add(
                Account(
                    phone=f"3374928991{n}",
                    country_iso="fr",
                    availability=availability,
                    liveness=Liveness.ALIVE,
                    vault_path=f"accounts/{n}",
                )
            )
        session.commit()
        yield session


def test_the_link_that_crashed_lists_the_accounts(session):
    """The operator's link, as the page sent it: a blank beside the tab's own state."""
    rows, total = inventory.list_accounts(
        session, _flt(availability=["", "sellable"]), page=1, page_size=50
    )
    assert total == 1 and rows[0].availability is Availability.SELLABLE


@pytest.mark.parametrize("field", ["availability", "liveness", "disposition"])
def test_a_blank_is_no_filter(field):
    assert tuple(getattr(_flt(**{field: [""]}), field)) == ()
    assert tuple(getattr(_flt(**{field: ["  "]}), field)) == ()


@pytest.mark.parametrize(
    ("field", "real"),
    [("availability", "sellable"), ("liveness", "alive"), ("disposition", "deleted")],
)
def test_a_state_that_does_not_exist_is_a_422_that_names_the_real_ones(field, real):
    with pytest.raises(ValidationError) as caught:
        _flt(**{field: ["nonsense"]})
    assert caught.value.http_status == 422
    assert "nonsense" in caught.value.message
    assert real in caught.value.message, "the answer names the states there are"


def test_a_real_state_still_filters(session):
    rows, total = inventory.list_accounts(
        session, _flt(availability=["sold"]), page=1, page_size=50
    )
    assert total == 1 and rows[0].availability is Availability.SOLD
