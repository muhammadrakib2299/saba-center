"""A sale names the account it was sold through, on the row and not only in the picker.

The operator connects more than one Telegram account on `/profile` — two on this installation,
*Md. Rakib* and one signed out — and every offer has recorded which of them made it since §158
(`offers.seller_account_id`). Three things read that column and all of them are aggregates: the
Sales page's account picker, its *elsewhere* figure, and the Buyers page's per-account totals.

**No row ever said it.** So on `/sales` with *All accounts* chosen, and on
`/inventory?availability=sold` which has no picker at all, two sales sitting next to each other
for the same buyer at the same price could have gone through different accounts and the table
drew them identically. The one question an operator asks of a mixed ledger — *which of mine sold
this* — was the one question the table could not answer.

The join already exists, written twice: `SalesSummaryOut.by_account` and
`reconciliation.earned_by`. These tests pin it onto the row, with the same fallback the picker
uses (label, then username, then the masked number) and the same refusal to guess: a sale whose
offer names no seller says so, rather than borrowing whichever account happens to be selected.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, CountrySource, Liveness, OfferState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, Sale, SellerAccount

HEADERS = {"X-Requested-With": "tg-sell"}

PHONE = "34600333214"
OTHER = "66820937389"

#: The two accounts on the operator's own `/profile`, named as they are named there.
MINE = "8801611345818"
THEIRS = "8801351643115"


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
    if buyer is None:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@TGLionAPI_bot",
            peer_id=7407502440,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _seller(session, phone: str, *, label: str, username: str = "") -> SellerAccount:
    row = SellerAccount(phone=phone, authorized=True, active=True, label=label, username=username)
    session.add(row)
    session.flush()
    return row


def _sold(session, buyer, *, phone: str, seller_id: int | None, cents: int = 80) -> Sale:
    """One number, sold through one account — the shape both screens draw."""
    when = utcnow() - timedelta(hours=1)
    session.add(
        Account(
            phone=phone,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            country_iso="es",
            country_source=CountrySource.E164,
            vault_path="",
        )
    )
    offer = Offer(
        account_phone=phone,
        buyer_id=buyer.id,
        seller_account_id=seller_id,
        state=OfferState.SETTLED,
        dry_run=False,
        queued_at=when,
        settled_at=when,
        price_cents=cents,
    )
    session.add(offer)
    session.flush()
    sale = Sale(
        offer_id=offer.id,
        buyer_id=buyer.id,
        account_phone=phone,
        price_cents=cents,
        currency="USD",
        price_source="bot_field",
        sold_at=when,
        verified_at=when,
        source="app",
    )
    session.add(sale)
    session.flush()
    return sale


@pytest.fixture()
def unlocked(client):
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return client


def _sales(client) -> list[dict]:
    response = client.get("/api/v1/sales")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _sold_rows(client) -> list[dict]:
    response = client.get("/api/v1/accounts", params={"availability": "sold"})
    assert response.status_code == 200, response.text
    return response.json()["items"]


# ------------------------------------------------------------------ the sales table


def test_a_sale_row_names_the_account_it_went_through(unlocked) -> None:
    """The Sales table's new column, on the endpoint that fills it."""
    with session_scope() as session:
        buyer = _buyer(session)
        mine = _seller(session, MINE, label="Md. Rakib", username="Mdrakib5561")
        _sold(session, buyer, phone=PHONE, seller_id=mine.id)

    (row,) = _sales(unlocked)

    assert row["seller_label"] == "Md. Rakib"
    assert row["seller_phone_masked"] == "88016…818"


def test_two_accounts_in_one_window_stay_apart(unlocked) -> None:
    """The case the column exists for: *All accounts* selected, two sellers, one buyer.

    Aggregates could already tell these apart; the rows could not, and the rows are what the
    operator reads.
    """
    with session_scope() as session:
        buyer = _buyer(session)
        mine = _seller(session, MINE, label="Md. Rakib")
        theirs = _seller(session, THEIRS, label="..")
        _sold(session, buyer, phone=PHONE, seller_id=mine.id)
        _sold(session, buyer, phone=OTHER, seller_id=theirs.id)

    by_phone = {row["phone"]: row["seller_label"] for row in _sales(unlocked)}

    assert by_phone == {PHONE: "Md. Rakib", OTHER: ".."}


# ------------------------------------------------------------------ the Sold view


def test_a_sold_account_names_the_account_that_sold_it(unlocked) -> None:
    """`/inventory?availability=sold` has no account picker at all, so the row is the only
    place this fact can appear."""
    with session_scope() as session:
        buyer = _buyer(session)
        mine = _seller(session, MINE, label="Md. Rakib", username="Mdrakib5561")
        _sold(session, buyer, phone=PHONE, seller_id=mine.id)

    (row,) = _sold_rows(unlocked)

    assert row["sold_by"] == "Md. Rakib"
    assert row["sold_by_masked"] == "88016…818"


def test_an_unsold_account_carries_no_seller(unlocked) -> None:
    """The field is the sale's, not the account's — a row with no sale draws nothing."""
    with session_scope() as session:
        session.add(
            Account(
                phone=OTHER,
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                country_iso="th",
                country_source=CountrySource.E164,
                vault_path="",
            )
        )

    response = unlocked.get("/api/v1/accounts", params={"availability": "sellable"})
    assert response.status_code == 200, response.text
    (row,) = response.json()["items"]

    assert row["sold_by"] is None
    assert row["sold_by_masked"] is None


# ------------------------------------------------- what it says when it does not know


def test_a_sale_with_no_seller_says_nothing_rather_than_borrowing_one(unlocked) -> None:
    """The refusal `earned_here` and `earned_by` already make, kept on the row.

    A sale reconstructed from a deleted account's chat, or typed in by hand, has no observed
    seller. Naming the connected account there would be an invention — and the picker's own
    third choice, *Not traceable to an account*, exists precisely because that population is
    real and must be visible rather than absorbed.
    """
    with session_scope() as session:
        buyer = _buyer(session)
        _seller(session, MINE, label="Md. Rakib")
        _sold(session, buyer, phone=PHONE, seller_id=None)

    (sale,) = _sales(unlocked)
    (account,) = _sold_rows(unlocked)

    assert sale["seller_label"] is None and sale["seller_phone_masked"] is None
    assert account["sold_by"] is None and account["sold_by_masked"] is None


def test_the_name_falls_back_the_way_the_picker_does(unlocked) -> None:
    """label → username → the masked number. One account here has no label, and the second
    has neither — which is what a freshly connected account looks like before Telegram's
    profile has been read."""
    with session_scope() as session:
        buyer = _buyer(session)
        no_label = _seller(session, MINE, label="", username="Mdrakib5561")
        nameless = _seller(session, THEIRS, label="", username="")
        _sold(session, buyer, phone=PHONE, seller_id=no_label.id)
        _sold(session, buyer, phone=OTHER, seller_id=nameless.id)

    by_phone = {row["phone"]: row["seller_label"] for row in _sales(unlocked)}

    assert by_phone[PHONE] == "Mdrakib5561"
    assert by_phone[OTHER] == "88013…115"


# ------------------------------------------------------------------ the download


def test_the_export_carries_the_same_column(unlocked) -> None:
    """§175's rule: the download is the rows on the screen. A column the table shows and the
    file omits makes the two disagree about the same window."""
    with session_scope() as session:
        buyer = _buyer(session)
        mine = _seller(session, MINE, label="Md. Rakib")
        _sold(session, buyer, phone=PHONE, seller_id=mine.id)

    response = unlocked.get("/api/v1/sales/export.csv")
    assert response.status_code == 200, response.text
    header, row = response.text.strip().splitlines()[:2]

    assert "sold_by" in header.split(",")
    assert "Md. Rakib" in row


def test_the_seller_scope_still_selects_what_the_column_shows(unlocked) -> None:
    """The column and the picker must agree — they are the same join, and a page that filters
    to one account and then prints another name on a row is worse than no column at all."""
    with session_scope() as session:
        buyer = _buyer(session)
        mine = _seller(session, MINE, label="Md. Rakib")
        theirs = _seller(session, THEIRS, label="..")
        _sold(session, buyer, phone=PHONE, seller_id=mine.id)
        _sold(session, buyer, phone=OTHER, seller_id=theirs.id)

    response = unlocked.get("/api/v1/sales", params={"seller": MINE})
    assert response.status_code == 200, response.text
    rows = response.json()["items"]

    assert [row["seller_label"] for row in rows] == ["Md. Rakib"]
