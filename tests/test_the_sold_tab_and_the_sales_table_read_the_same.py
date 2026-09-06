"""The Sold view and the Sales table are the same rows read from two directions (D66).

Until §171 an account row carried the price and the verification but not the quote or the
buyer's window, so a sale paid under quote and a sale past its window both read the same on
the Sold view; and the account *detail* — the drawer — carried no sale at all, because the
list joined it (§147) and the detail never did. These tests hold the row, the drawer, and a
frozen account's refused sale.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Sale
from app.server.services import manual_sales
from app.server.services.buyers import seed_buyers
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447932325217"
BUYER = "tg_get2"


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text


@pytest.fixture()
def sold(data_dir: Path, tmp_path: Path) -> int:
    """A sale on the books, the account `sold`, a quote above what was paid."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=40, sign_out=False
        )
        sale = session.get(Sale, result["sale_id"])
        sale.quoted_price_cents = 65
        sale.verification_deadline_at = utcnow() + timedelta(hours=6)
    return result["sale_id"]


def test_the_sold_row_carries_the_quote_and_the_window(sold: int, client) -> None:
    _unlock(client)
    rows = client.get("/api/v1/accounts?availability=sold").json()["items"]
    (row,) = [r for r in rows if r["phone"] == PHONE]
    assert row["sold_to"] == BUYER
    assert row["sold_price_cents"] == 40 and row["sold_quoted_cents"] == 65
    assert row["sold_deadline_at"] is not None
    assert row["sold_verified_at"] is None and row["sold_rejected_at"] is None


def test_the_drawer_carries_the_sale_too(sold: int, client) -> None:
    _unlock(client)
    detail = client.get(f"/api/v1/accounts/{PHONE}").json()
    assert detail["sold_to"] == BUYER, "the detail joined nothing before §171"
    assert detail["sold_quoted_cents"] == 65 and detail["sold_price_cents"] == 40
    assert detail["sold_source"] == "manual" and detail["sold_at"] is not None
    assert detail["sold_signed_out"] is False, "sign_out=False: the credential is still ours"


def test_a_frozen_accounts_drawer_says_the_sale_was_refused(sold: int, client) -> None:
    with session_scope() as session:
        session.get(Sale, sold).rejected_at = utcnow()
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.FROZEN
    _unlock(client)
    detail = client.get(f"/api/v1/accounts/{PHONE}").json()
    assert detail["availability"] == "quarantined" and detail["disposition"] == "frozen"
    assert detail["sold_rejected_at"] is not None, "the refusal is on the drawer, not only the note"
    # And the Sold view does not list it: a refused sale is not a sold account (D62).
    phones = {r["phone"] for r in client.get("/api/v1/accounts?availability=sold").json()["items"]}
    assert PHONE not in phones


def test_an_unsold_account_carries_no_sale(data_dir: Path, tmp_path: Path, client) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    _unlock(client)
    detail = client.get(f"/api/v1/accounts/{PHONE}").json()
    assert detail["sold_at"] is None and detail["sold_quoted_cents"] is None
    assert detail["sold_signed_out"] is True, "nothing to sign out of must never read as unfinished"
