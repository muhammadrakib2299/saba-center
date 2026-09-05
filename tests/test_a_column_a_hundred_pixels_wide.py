"""What the *Worth* column has to say, in the room it has to say it.

The cell is a hundred and fifty pixels, it sits on every row of Inventory, and until now it
said one thing: a price, and one buyer's full name under it. Three separate problems in that.

**The name did not fit.** `TG-LioN | API` truncates to `TG-LioN | A…` at this width — the one
place the buyer is read most often is the one place it could not be read. So a buyer gets a
second, shorter name. It is deliberately **not derived**: *BOT - STAR* → *Bot star* is a rule,
but *TG GET* → *Tg_gete* is a preference, and a preference belongs in a column an operator can
edit rather than in a function they cannot.

**Buyers tie.** Three buyers pay $1.00 for Germany. Naming whichever the price list yielded
first read as a decision that had been made, when in fact the choice was free — and, worse,
filtering by *best buyer* hid the row from the two who would have paid exactly the same for it.

**One number cannot say what a country is worth.** The runner-up is what is still on the table
if the winner fills up, and it was nowhere on the page.

These are the backend halves: the column, the seed, the API field and the edit. The cell itself
is `.tsx` and there is still no test runner for that here.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer
from app.server.services import buyers as buyers_service

HEADERS = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def seeded(client):
    from tests.conftest import TEST_PASSPHRASE

    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert unlocked.status_code == 200, unlocked.text
    with session_scope() as session:
        buyers_service.seed_buyers(session)
    return client


def _buyers(client) -> dict[str, dict]:
    response = client.get("/api/v1/buyers")
    assert response.status_code == 200, response.text
    return {row["key"]: row for row in response.json()}


# ------------------------------------------------------------------ the short name


def test_every_seeded_buyer_has_a_name_that_fits(seeded) -> None:
    """The four the operator asked for, by name.

    Pinned rather than merely "not empty": these are the strings that appear on every row of
    the busiest screen in the application, and a silent change to one of them is a change to
    what the operator reads a hundred times a day.
    """
    rows = _buyers(seeded)

    assert rows["tglion"]["short_name"] == "TG_Lion"
    assert rows["tg_get2"]["short_name"] == "Tg_gete"
    assert rows["newone"]["short_name"] == "New one"
    assert rows["botstar"]["short_name"] == "Bot start"


def test_every_short_name_fits_the_cell(seeded) -> None:
    """The property that actually matters, which is not "shorter than the display name".

    This test first asserted that, and `Tg_gete` (7) against `TG GET` (6) failed it — correctly.
    *TG GET* was never the problem; it fits already. The requirement is the cell: two names side
    by side on the tie line, plus a runner-up under them, in 150px. Twelve characters is what
    that holds, and every seeded name is inside it — including one that happens to be a
    character longer than the name it stands in for, which is the operator's preference and
    theirs to make.
    """
    for row in _buyers(seeded).values():
        assert len(row["short_name"]) <= 12, f"{row['key']} will not fit the cell"
        assert row["short_name"].strip() == row["short_name"], "no padding to eat the width"
        assert row["short_name"].isprintable(), "one line, drawn as written"


def test_the_display_name_is_untouched(seeded) -> None:
    """A second name, not a rename. The Buyers page, the toasts and every audit line still
    say the buyer's own name — there is room for it there."""
    rows = _buyers(seeded)

    assert rows["tglion"]["display_name"] == "TG-LioN | API"
    assert rows["newone"]["display_name"] == "NewOne Receiver"
    assert rows["botstar"]["display_name"] == "BOT - STAR"


def test_the_operator_can_change_it(seeded) -> None:
    """*Tg_gete* is a preference, and the point of storing it is that it can be corrected
    without a release."""
    response = seeded.patch(
        "/api/v1/buyers/tg_get2", json={"short_name": "TG GET"}, headers=HEADERS
    )

    assert response.status_code == 200, response.text
    assert response.json()["short_name"] == "TG GET"
    assert _buyers(seeded)["tg_get2"]["short_name"] == "TG GET"


def test_clearing_it_falls_back_rather_than_leaving_a_blank(seeded) -> None:
    """Empty means *use the display name*, not *show nothing*. A cleared field that emptied
    the cell would be a way to break a column from a text box."""
    response = seeded.patch("/api/v1/buyers/tglion", json={"short_name": "   "}, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["short_name"] is None, "null is the signal the cell falls back on"


def test_a_buyer_added_later_needs_no_short_name(data_dir) -> None:
    """`NULL` is a valid answer, so nothing has to remember this field exists."""
    with session_scope() as session:
        session.add(Buyer(key="later", display_name="Someone New", bot_handle="@later_bot"))

    with session_scope() as session:
        added = session.scalar(select(Buyer).where(Buyer.key == "later"))
        assert added.short_name is None


def test_a_short_name_is_not_a_second_key(seeded) -> None:
    """It is a label. Nothing routes, matches or settles on it, and the key is still what the
    API speaks — so a rename can never change which buyer a run talks to."""
    seeded.patch("/api/v1/buyers/tglion", json={"short_name": "Tg_gete"}, headers=HEADERS)

    rows = _buyers(seeded)
    assert rows["tglion"]["key"] == "tglion"
    assert rows["tg_get2"]["key"] == "tg_get2"
    assert rows["tglion"]["short_name"] == rows["tg_get2"]["short_name"], "duplicates are allowed"


# ------------------------------------- the sale a row can still act on


def test_a_sold_row_carries_the_offer_behind_it(client, data_dir, tmp_path) -> None:
    """*blocked — sign the account out* was on screen with nothing on the row that could.

    TG GET will not credit while our own session is live, so a sale whose credential is still
    signed in is unfinished business. The row now carries the offer id, which is what turns
    that sentence into a button.
    """
    from app.server.domain.states import Availability
    from app.server.infra.models import Offer, Sale
    from app.server.services import buyers as buyers_seed
    from app.server.services import inventory
    from app.server.services.importing import Importer
    from tests.conftest import TEST_PASSPHRASE, make_pair

    phone = "491625676616"
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    make_pair(tmp_path / "d", phone)
    Importer().run(tmp_path / "d")

    with session_scope() as session:
        buyers_seed.seed_buyers(session)
        buyer = session.scalar(select(Buyer).order_by(Buyer.id))
        account = inventory.get_account(session, phone)
        account.availability = Availability.SOLD
        offer = Offer(
            buyer_id=buyer.id, account_phone=phone, state="settled", dry_run=False, signed_out=False
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=phone,
                price_cents=100,
                price_source="quoted",
                source="manual",
            )
        )
        offer_id = offer.id

    rows = client.get("/api/v1/accounts", params={"availability": "sold"}).json()["items"]
    row = next(item for item in rows if item["phone"] == phone)

    assert row["sold_offer_id"] == offer_id
    assert row["sold_signed_out"] is False, (
        "the credential is still live — this is the one to act on"
    )


def test_a_sale_with_no_offer_of_ours_invites_nothing(client, data_dir, tmp_path) -> None:
    """A sale reconstructed from the buyer's own chat has no offer, and must not read as an
    unfinished sign-out — there is nothing here to sign out, and offering it would be a button
    that can only fail."""
    from app.server.domain.states import Availability
    from app.server.infra.models import Sale
    from app.server.services import buyers as buyers_seed
    from app.server.services import inventory
    from app.server.services.importing import Importer
    from tests.conftest import TEST_PASSPHRASE, make_pair

    phone = "491625676616"
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    make_pair(tmp_path / "d", phone)
    Importer().run(tmp_path / "d")

    with session_scope() as session:
        buyers_seed.seed_buyers(session)
        buyer = session.scalar(select(Buyer).order_by(Buyer.id))
        inventory.get_account(session, phone).availability = Availability.SOLD
        session.add(
            Sale(
                offer_id=None,
                buyer_id=buyer.id,
                account_phone=phone,
                price_cents=100,
                price_source="quoted",
                source="buyer_history",
            )
        )

    rows = client.get("/api/v1/accounts", params={"availability": "sold"}).json()["items"]
    row = next(item for item in rows if item["phone"] == phone)

    assert row["sold_offer_id"] is None
    assert row["sold_signed_out"] is True, "no offer means nothing to finish"
