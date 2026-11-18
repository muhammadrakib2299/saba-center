"""Inventory's Sold tab and the Sales page say the same money about one sale.

A correction to a sale is a row of its own (**B19**: a credit that differs from the receipt, a
figure put right by hand), never an edit of the figure booked first. The Sales page has shown
the booked figure plus its corrections — `net_cents` — as *Paid* since `ledger.net_sql`
(`lessons.md` §24). Inventory's Sold tab and the account drawer read the account row's
`sold_price_cents`, which was the booked figure alone (`AccountSummary.from_account`,
`accounts._sales_for`): a sale booked at $0.40 and corrected to $0.60 read $0.60 on one page and
$0.40 on the other. Found by the audit of how a sale run is shown to the operator (2026-11-18,
its F11).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import Availability, Liveness, Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Sale, SaleAdjustment
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}
CORRECTED = "526862462272"
UNCORRECTED = "526862462299"


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _reader() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    return {**LOCAL, "x-api-key": token}


def _two_sales_one_corrected() -> None:
    with session_scope() as session:
        buyer = Buyer(
            key="tg_get",
            display_name="TG GET",
            bot_handle="tg_get_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(buyer)
        session.flush()
        for phone in (CORRECTED, UNCORRECTED):
            session.add(
                Account(
                    phone=phone,
                    country_iso="mx",
                    availability=Availability.SOLD,
                    liveness=Liveness.ALIVE,
                    vault_path=f"/vault/accounts/{phone}",
                )
            )
            session.add(
                Sale(
                    buyer_id=buyer.id,
                    account_phone=phone,
                    account_country_iso="mx",
                    price_cents=40,
                    sold_at=utcnow() - timedelta(hours=1),
                )
            )
        session.flush()
        corrected = session.query(Sale).filter(Sale.account_phone == CORRECTED).one()
        # Two corrections, so the figure is their sum and not the last one.
        session.add_all(
            [
                SaleAdjustment(
                    sale_id=corrected.id, delta_cents=25, reason="the credit was higher"
                ),
                SaleAdjustment(sale_id=corrected.id, delta_cents=-5, reason="a fee"),
            ]
        )


def _by_phone(rows: list[dict]) -> dict[str, dict]:
    return {row["phone"]: row for row in rows}


def test_the_sold_tab_says_what_the_sales_page_says(client) -> None:
    _two_sales_one_corrected()
    headers = _reader()

    sold = _by_phone(
        client.get("/api/v1/accounts?availability=sold", headers=headers).json()["items"]
    )
    sales = _by_phone(client.get("/api/v1/sales", headers=headers).json()["items"])

    assert sales[CORRECTED]["net_cents"] == 60
    assert sold[CORRECTED]["sold_price_cents"] == sales[CORRECTED]["net_cents"]
    assert sold[UNCORRECTED]["sold_price_cents"] == sales[UNCORRECTED]["net_cents"] == 40


def test_the_account_drawer_says_it_too(client) -> None:
    _two_sales_one_corrected()

    detail = client.get(f"/api/v1/accounts/{CORRECTED}", headers=_reader())

    assert detail.status_code == 200, detail.text
    assert detail.json()["sold_price_cents"] == 60
