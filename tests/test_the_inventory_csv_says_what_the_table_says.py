"""The Inventory's CSV: what the table shows, in a file that Excel reads (``todo.md`` §53, 17).

It had no note, though ``docs/UI-UX.md`` said it has. From the Sold tab it said no buyer, no price
and no date. And nothing in it told Excel that it is UTF-8, so a name that is not in plain letters
could come out broken. The middle of a number stays hidden unless ``reveal`` is asked for.
"""

from __future__ import annotations

import asyncio
import csv
import io

import pytest

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Sale, SaleAdjustment

SOLD, IN_STOCK = "15550000001", "15550000002"


@pytest.fixture
def session():
    from app.server.schema import ensure_schema

    ensure_schema()
    with session_scope() as opened:
        buyer = Buyer(key="lion", display_name="Lion | API", bot_handle="@lion_bot", active=True)
        opened.add(buyer)
        for phone, state in ((SOLD, Availability.SOLD), (IN_STOCK, Availability.SELLABLE)):
            opened.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    availability=state,
                    liveness=Liveness.ALIVE,
                    first_name="Анна",
                    notes="=first line\nsecond line",
                    imported_at=utcnow(),
                )
            )
        opened.flush()
        sale = Sale(
            account_phone=SOLD,
            buyer_id=buyer.id,
            price_cents=90,
            quoted_price_cents=100,
            price_source="receipt",
            sold_at=utcnow(),
        )
        opened.add(sale)
        opened.flush()
        opened.add(SaleAdjustment(sale_id=sale.id, delta_cents=-5, reason="corrected"))
        opened.flush()
        yield opened


def _file(session, **asked) -> bytes:
    from app.server.api.routes.accounts import export_accounts_csv

    answer = export_accounts_csv(session=session, _="operator", **asked)

    async def read() -> bytes:
        parts = [part async for part in answer.body_iterator]
        return b"".join(p.encode("utf-8") if isinstance(p, str) else p for p in parts)

    return asyncio.run(read())


def _rows(session, **asked) -> dict[str, dict[str, str]]:
    text = _file(session, **asked).decode("utf-8-sig")
    return {row["phone"]: row for row in csv.DictReader(io.StringIO(text))}


def test_the_file_says_that_it_is_utf_8(session):
    assert _file(session).startswith(b"\xef\xbb\xbf")


def test_the_note_is_in_it_whole_and_is_not_a_formula(session):
    assert _rows(session, reveal=True)[IN_STOCK]["note"] == "'=first line\nsecond line"


def test_a_sold_number_says_to_whom_for_how_much_and_when(session):
    rows = _rows(session, reveal=True)
    sold = rows[SOLD]
    assert sold["sold_to"] == "Lion | API"
    assert (sold["quoted_cents"], sold["paid_cents"]) == ("100", "85"), "corrections are in it"
    assert sold["sold_at"]
    stock = rows[IN_STOCK]
    assert [stock[k] for k in ("sold_to", "sold_at", "quoted_cents", "paid_cents")] == [""] * 4


def test_the_middle_of_a_number_stays_hidden(session):
    assert IN_STOCK not in _rows(session)
