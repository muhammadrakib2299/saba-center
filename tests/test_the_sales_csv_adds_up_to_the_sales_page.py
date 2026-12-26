"""The sales CSV adds up to what the Sales page says, and hides a number everywhere in it.

`GET /sales/export.csv` wrote the figure each sale was booked at, for every sale. The page shows
that figure with its corrections (**B19**) and counts a refused sale as no money, so the file's
`paid_cents` came to more than the page: a refused sale read as income, and nothing in the file
said that it was refused. And the phone column was masked while `raw_line`, the buyer's own
sentence, carried the same number in full. Both found on 2026-12-25 (`bugs.md`).
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import Transport
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, Sale, SaleAdjustment
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import api_keys

CORRECTED = "526862462272"
REFUSED = "526862462273"
WAITING = "526862462274"
BLOCKED = "526862462275"
UNSTATED = "526862462276"
UNSTATED_CORRECTED = "526862462277"

AT = datetime(2026, 11, 2, 9, 30, tzinfo=UTC)

#: The columns the file had. A script that reads it by position still finds them there.
AS_IT_WAS = [
    "sold_at",
    "phone",
    "country",
    "buyer",
    "sold_by",
    "quoted_cents",
    "paid_cents",
    "price_source",
    "verification_deadline_at",
    "verified_at",
    "blocked_at",
    "source",
    "raw_line",
]


@pytest.fixture
def ask():
    """The books with one sale of every kind, and a program's key to read them with."""
    ensure_schema()
    with session_scope() as session:
        buyer = Buyer(
            key="tg_get", display_name="TG GET", bot_handle="a_bot", transport=Transport.BOT_CHAT
        )
        session.add(buyer)
        session.flush()

        def sale(phone: str, cents: int, *corrections: int, **more) -> None:
            row = Sale(
                buyer_id=buyer.id, account_phone=phone, price_cents=cents, sold_at=AT, **more
            )
            session.add(row)
            session.flush()
            for delta in corrections:
                session.add(SaleAdjustment(sale_id=row.id, delta_cents=delta, reason="a word"))

        sale(
            CORRECTED,
            40,
            25,
            -5,
            verified_at=AT,
            raw_price_line=f"Congrats +{CORRECTED} Add 0.60$",
        )
        sale(REFUSED, 100, 10, rejected_at=AT, raw_price_line="+52 686 246 2273 was received")
        sale(WAITING, 70)
        sale(BLOCKED, 90, blocked_at=AT)
        sale(UNSTATED, 0, verified_at=AT, price_source="unstated")
        sale(UNSTATED_CORRECTED, 0, 55, verified_at=AT, price_source="unstated")
        token = api_keys.mint(session, name="reader", scopes=[]).token

    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    def get(path: str):
        answer = client.get(
            f"/api/v1{path}", headers={"host": "127.0.0.1:8765", "x-api-key": token}
        )
        assert answer.status_code == 200, answer.text
        return answer

    return get


def _rows(answer) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(answer.text)))


def _by_phone(ask) -> dict[str, dict[str, str]]:
    return {row["phone"]: row for row in _rows(ask("/sales/export.csv?reveal=true"))}


def _paid(rows) -> int:
    return sum(int(row["paid_cents"] or 0) for row in rows)


def test_what_was_paid_adds_up_to_what_the_page_says(ask):
    page = ask("/sales/summary").json()
    assert _paid(_rows(ask("/sales/export.csv"))) == page["net_cents"]


@pytest.mark.parametrize("status", ["verified", "pending", "blocked", "rejected"])
def test_the_sales_of_one_status_are_the_ones_the_page_counts(ask, status):
    page = ask("/sales/summary").json()
    rows = [row for row in _rows(ask("/sales/export.csv")) if row.get("status") == status]
    assert len(rows) == page[f"{status}_count"]
    assert _paid(rows) == (0 if status == "rejected" else page[f"{status}_cents"])


def test_a_refused_sale_says_so_and_was_paid_nothing(ask):
    row = _by_phone(ask)[REFUSED]
    assert row["paid_cents"] == "0"
    assert row["booked_cents"] == "100"
    assert row["rejected_at"] == AT.isoformat()


def test_a_corrected_sale_shows_the_first_figure_and_the_correction(ask):
    row = _by_phone(ask)[CORRECTED]
    assert (row["booked_cents"], row["corrections_cents"], row["paid_cents"]) == ("40", "20", "60")


def test_a_figure_nobody_stated_is_blank_until_a_correction_gives_one(ask):
    rows = _by_phone(ask)
    assert (rows[UNSTATED]["booked_cents"], rows[UNSTATED]["paid_cents"]) == ("", "")
    corrected = rows[UNSTATED_CORRECTED]
    assert (corrected["booked_cents"], corrected["paid_cents"]) == ("", "55")


def test_a_number_is_hidden_in_the_buyers_words_too(ask):
    text = ask("/sales/export.csv").text
    assert "Congrats" in text and "was received" in text, "the words themselves are kept"
    for phone in (CORRECTED, REFUSED):
        assert phone not in text
    assert "686 246 2273" not in text


def test_a_person_who_asks_for_the_numbers_gets_the_words_as_they_were(ask):
    assert _by_phone(ask)[CORRECTED]["raw_line"] == f"Congrats +{CORRECTED} Add 0.60$"


def test_the_columns_it_had_are_where_they_were(ask):
    header = next(csv.reader(io.StringIO(ask("/sales/export.csv").text)))
    assert header[: len(AS_IT_WAS)] == AS_IT_WAS
