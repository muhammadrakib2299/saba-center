"""A sale counts down to the deadline the buyer stated, not to the buyer's average.

`buyers.verification_seconds` is one number for a whole buyer. TG-Lion's is 18 hours — but
its receipt quotes a **per-country** wait, and on 2026-08-31 a real Suriname sale came back
with *"Country wait time: 6 hrs"*. The manual path used the buyer-wide figure, so the sale
counted down to a deadline twelve hours later than the one the buyer had just given: the
difference between "chase this now" and "it is fine".

The parser has always been able to read it (`buyer_messages._TGLION_WAIT_HOURS`) and the
automated path has always used it. Only the panel the operator actually sells through was
guessing.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Sale
from app.server.services import manual_sales
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "2385912118"
BUYER = "tglion"

#: What TG-Lion actually replied, verbatim, for +5978942416 on 2026-08-31.
RECEIPT = """Account Received completed-[ 🇸🇷 ]
⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯
• Number: +5978942416
• Sell price: 0.70 USD ✓
• Country wait time: 6 hrs ✓"""


@pytest.fixture()
def sellable(data_dir: Path, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE


def _window(note: str | None) -> int | None:
    with session_scope() as session:
        return manual_sales.verification_window(get_buyer(session, BUYER), note)


def test_the_receipt_wins_over_the_buyers_average(sellable) -> None:
    assert _window(RECEIPT) == 6 * 3600


def test_without_a_receipt_the_buyer_figure_still_applies(sellable) -> None:
    """Nothing regresses for an operator who does not paste the line."""
    assert _window(None) == 18 * 3600
    assert _window("") == 18 * 3600
    assert _window("sold it, seemed fine") == 18 * 3600


def test_a_receipt_with_no_wait_time_falls_back(sellable) -> None:
    """Most TG-Lion countries are instant and the receipt simply omits the line."""
    instant = "Account Received completed-[ 🇬🇧 ]\n• Number: +447700900123\n• Sell price: 0.55 USD"
    assert _window(instant) == 18 * 3600


def test_the_recorded_sale_carries_the_stated_deadline(sellable) -> None:
    """End to end: the number on the row is the one the buyer named."""
    with session_scope() as session:
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=70, note=RECEIPT, sign_out=False
        )
        sale = session.get(Sale, result["sale_id"])
        assert sale is not None
        assert sale.verification_deadline_at is not None
        window = sale.verification_deadline_at - sale.sold_at
        assert window == timedelta(hours=6), "six hours, because that is what TG-Lion said"


def test_a_sale_without_the_line_keeps_the_old_behaviour(sellable) -> None:
    with session_scope() as session:
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=70, note=None, sign_out=False
        )
        sale = session.get(Sale, result["sale_id"])
        assert sale.verification_deadline_at - sale.sold_at == timedelta(hours=18)
