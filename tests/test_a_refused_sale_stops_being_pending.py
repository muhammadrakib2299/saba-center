"""A sale the buyer refused is over, and the Sales page has to say so.

TG GET ends a sale it will not pay for like this:

    ⚠️ Number verification expired..
    - Number: +380964802015
    - Nothing was added to your balance..
    - Reason: Number deleted or withdrawn..

24 of them in ninety days. `rejected_at` has existed on `sales` since P1 and was **read in
three places and written in none**: `notifications` excludes rejected sales from its overdue
notice and `reporting` from its unverified count, and neither exclusion could ever fire. So a
refused sale sat *pending* for ever — money that will never come, displayed as money still
expected, and chased once a day for it.

The blocked branch three lines above it in `reconciliation._apply` has always recorded itself
on the sale. This is the same fact with a worse ending: blocked can still pay once we sign
out, refused never will.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Sale
from app.server.services import manual_sales, reconciliation
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "380964802015"
BUYER = "tg_get2"

REFUSED = (
    "⚠️ Number verification expired.. \n"
    "- Number: +380964802015\n"
    "- Nothing was added to your balance..\n"
    "- Reason: Number deleted or withdrawn.."
)
CREDITED = (
    "🎉 Congratulations, the number +380964802015 has been verified and 0.70$ has been added "
    "to your account ✅"
)
BLOCKED = (
    "Cannot verify the account with number +380964802015, you have an active session you "
    "haven't logged out from. Please wait 24 hours to verify the number ⏰•"
)


def test_the_refusal_reads_as_a_rejection() -> None:
    event = parse_event(REFUSED)
    assert event is not None
    assert event.kind is EventKind.REJECTED
    assert event.phone == PHONE


@pytest.fixture()
def sold_by_hand(data_dir: Path, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=70, sign_out=False
        )
    return result["sale_id"]


def _ingest(*messages: str) -> None:
    with session_scope() as session:
        reconciliation.ingest(session, get_buyer(session, BUYER), list(messages))


def test_a_refusal_is_recorded_on_the_sale(sold_by_hand: int) -> None:
    _ingest(REFUSED)

    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.rejected_at is not None, "the sale was refused and nothing said so"
        assert sale.verified_at is None, "a refusal is not a credit"


def test_a_refusal_clears_a_block_rather_than_leaving_both(sold_by_hand: int) -> None:
    """Blocked means *waiting on our sign-out*. Once the buyer has refused there is nothing
    left to wait for, and a row claiming both would tell the operator to go and fix it."""
    _ingest(BLOCKED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).blocked_at is not None

    _ingest(REFUSED)
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.rejected_at is not None
        assert sale.blocked_at is None


def test_a_credit_already_read_is_not_unmade_by_a_later_refusal(sold_by_hand: int) -> None:
    """The money landed. A refusal arriving afterwards — about a re-offer of the same number,
    or the buyer tidying up — must not turn a paid sale into a refused one."""
    _ingest(CREDITED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).verified_at is not None

    _ingest(REFUSED)
    with session_scope() as session:
        sale = session.get(Sale, sold_by_hand)
        assert sale.verified_at is not None, "the credit stands"
        assert sale.rejected_at is None


def test_a_refusal_is_recorded_once(sold_by_hand: int) -> None:
    """Buyers repeat themselves. The first refusal is when it happened."""
    _ingest(REFUSED)
    with session_scope() as session:
        first = session.get(Sale, sold_by_hand).rejected_at

    _ingest(REFUSED)
    with session_scope() as session:
        assert session.get(Sale, sold_by_hand).rejected_at == first


def test_a_refused_sale_is_no_longer_chased(sold_by_hand: int) -> None:
    """The point of the whole change. `notifications` and `reporting` both already exclude
    rejected sales — this is the first time the exclusion can fire."""
    from app.server.services import notifications

    _ingest(REFUSED)

    with session_scope() as session:
        keys = {notice["key"] for notice in notifications.collect(session)}
        assert "sales_overdue" not in keys, "a refused sale is not overdue, it is finished"


# ------------------------------------------- the row carries what the cell needs


def test_a_sale_row_carries_the_number_and_the_dial_code(sold_by_hand: int, client) -> None:
    """The Sales table draws the same Number and Country cells as Inventory, and those need
    more than the masked string the row used to carry.

    `PhoneCell` reveals and copies, so it needs the number itself; `CountryCell` prints
    `🇺🇦 Ukraine +380`, so it needs the dial code. Neither was in `SaleOut`, which is why the
    same account read two different ways on two screens.
    """
    client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers={"X-Requested-With": "tg-sell"},
    )
    body = client.get("/api/v1/sales").json()
    row = next(item for item in body["items"] if item["id"] == sold_by_hand)

    assert row["phone"] == PHONE, "the number itself, for reveal-and-copy"
    assert row["phone_masked"] != PHONE, "and still masked by default"
    assert row["country_iso"] == "ua"
    assert row["dial_code"] == "+380", "so the country reads the way Inventory prints it"


def test_a_sale_reconstructed_from_a_credit_message_still_knows_its_country(
    data_dir, tmp_path
) -> None:
    """The number *is* the country, and it is there whether the account is or not.

    A sale rebuilt from a buyer's own credit message names a number this machine may never
    have held, so `account` is None — and the country was simply left NULL. On a freshly
    connected account that is every sale there is: 456 of them read *Unknown · no country*
    while their numbers said Greece and Ukraine in plain sight, and the by-country chart
    collapsed to a single "??" bar.

    Inventory's column has always been "resolved from the number itself; the sidecar is only
    a fallback". This is the same rule where there is no sidecar.
    """
    from sqlalchemy import select as _select

    with session_scope() as session:
        seed_buyers(session)

    # +380… Ukraine, and no account for it anywhere in inventory.
    with session_scope() as session:
        reconciliation.ingest(
            session,
            get_buyer(session, BUYER),
            [
                "🎉 Congratulations, the number +380964802015 has been verified and 0.70$ "
                "has been added to your account ✅"
            ],
        )

    with session_scope() as session:
        sale = session.scalar(_select(Sale).where(Sale.account_phone == "380964802015"))
        assert sale is not None, "the credit should have booked a sale"
        assert sale.account_country_iso == "ua", "the country was in the number"


def test_a_number_e164_cannot_place_stays_honestly_unknown(data_dir, tmp_path) -> None:
    """`resolve_country` returns None rather than guessing, and that must survive to the row —
    an invented country is worse than none, because routing acts on it (**R4**)."""
    from sqlalchemy import select as _select

    with session_scope() as session:
        seed_buyers(session)
    with session_scope() as session:
        reconciliation.ingest(
            session,
            get_buyer(session, BUYER),
            [
                "🎉 Congratulations, the number +9999999999 has been verified and 0.10$ "
                "has been added to your account ✅"
            ],
        )
    with session_scope() as session:
        sale = session.scalar(_select(Sale).where(Sale.account_phone == "9999999999"))
        assert sale is not None
        assert sale.account_country_iso is None, "unplaceable is not a country"


def test_a_confirmation_with_no_amount_is_unpriced_rather_than_free(data_dir, tmp_path) -> None:
    """BOT - STAR confirms without ever naming a figure.

        🎉 Congratulations, number +66820937389 confirmed

    Its offer was on an inline button, which is not message text and never reaches the
    record. Booking that at zero says the sale earned nothing — on this machine it would
    have added 140 sales worth $0.00 and pulled the average sale from $0.72 to $0.55, all
    from a parser's silence rather than anything a buyer did.
    """
    from sqlalchemy import select as _select

    with session_scope() as session:
        seed_buyers(session)
    with session_scope() as session:
        reconciliation.ingest(
            session,
            get_buyer(session, "botstar"),
            [
                "🎉 Congratulations, number +66820937389 confirmed\n\nSend command /help to view the guide."
            ],
        )

    with session_scope() as session:
        sale = session.scalar(_select(Sale).where(Sale.account_phone == "66820937389"))
        assert sale is not None, "the buyer confirmed it; it is a sale"
        assert sale.price_cents == 0, "there is no figure to record"
        assert sale.price_source == "unstated", (
            "and the row has to say the price is unknown, not zero"
        )
        assert sale.account_country_iso == "th", "the number is Thai"


def test_a_buyer_that_states_its_price_is_untouched(data_dir, tmp_path) -> None:
    """The other two name the amount, and must keep saying so."""
    from sqlalchemy import select as _select

    with session_scope() as session:
        seed_buyers(session)
    with session_scope() as session:
        reconciliation.ingest(session, get_buyer(session, BUYER), [CREDITED])

    with session_scope() as session:
        sale = session.scalar(_select(Sale).where(Sale.account_phone == PHONE))
        assert sale.price_cents == 70
        assert sale.price_source == "bot_field"


def test_the_summary_says_not_stated_rather_than_zero(client, data_dir) -> None:
    """The books page was reporting BOT - STAR as **$0.00** beside two buyers with money.

    On the operator's machine that row is 140 real sales — confirmed, signed out, on the
    books — whose amount the buyer never named, because its offer is on an inline button and
    a button is not message text. The sale rows already said so (the price column draws an
    em dash, not a figure); the *by buyer* chart did not, and printed the sum of 140 zeroes.

    A zero is only readable next to a count of how many silences went into it, so the
    endpoint carries `unpriced` on every total it reports.
    """
    client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers={"X-Requested-With": "tg-sell"},
    )

    with session_scope() as session:
        seed_buyers(session)
    with session_scope() as session:
        # One buyer that names its figure, one that never does.
        reconciliation.ingest(session, get_buyer(session, BUYER), [CREDITED])
        reconciliation.ingest(
            session,
            get_buyer(session, "botstar"),
            [
                "\U0001f389 Congratulations, number +66820937389 confirmed\n\nSend command /help to view the guide."
            ],
        )

    summary = client.get("/api/v1/sales/summary").json()
    by_buyer = {row["buyer"]: row for row in summary["per_buyer"]}

    assert by_buyer["botstar"]["sales"] == 1
    assert by_buyer["botstar"]["gross_cents"] == 0
    assert by_buyer["botstar"]["unpriced"] == 1, (
        "the chart needs this to print 'not stated' instead of $0.00"
    )

    assert by_buyer[BUYER]["gross_cents"] == 70
    assert by_buyer[BUYER]["unpriced"] == 0, "a buyer that states its price is untouched"

    # And the same fact at the top, so the headline total is readable too.
    assert summary["count"] == 2
    assert summary["gross_cents"] == 70
    assert summary["unpriced_count"] == 1

    # Every country total carries it as well — a country whose only sales came from this
    # buyer would otherwise read as worthless rather than as unmeasured.
    by_country = {row["country"]: row for row in summary["per_country"]}
    assert by_country["th"]["unpriced"] == 1
    assert by_country["th"]["gross_cents"] == 0


def test_a_reconstructed_sale_records_whose_history_produced_it(data_dir) -> None:
    """Swapping Telegram accounts must not leave the old one's takings looking like yours.

    `sellers.delete_account` keeps the sales of a deleted account on purpose — *"a run or an
    offer is the ledger's fact"*. That is right, and it is only survivable if the sales can
    still be told apart afterwards. They could not: `ingest` was given the connected account
    it was reading, stamped it on the message and on the balance, and dropped it one call
    later, so every reconstructed offer was anonymous.

    The operator hit exactly that. After swapping accounts the Buyers page reported 263 sales
    against TG-Lion while TG-Lion's own books said 31 — both true, about different accounts,
    and nothing on the page or in the database could separate them.
    """
    from sqlalchemy import select as _select

    from app.server.infra.models import Offer, SellerAccount

    with session_scope() as session:
        seed_buyers(session)
        session.add(SellerAccount(phone="10000000000", authorized=True, active=True, label="mine"))
        session.flush()

    with session_scope() as session:
        seller = session.scalar(_select(SellerAccount))
        reconciliation.ingest(
            session, get_buyer(session, BUYER), [CREDITED], seller_account_id=seller.id
        )
        seller_id = seller.id

    with session_scope() as session:
        offer = session.scalar(_select(Offer).where(Offer.account_phone == PHONE))
        assert offer is not None
        assert offer.seller_account_id == seller_id, (
            "the sale must know which connected account's history produced it"
        )


def test_a_live_run_keeps_its_own_seller(data_dir) -> None:
    """Reconciliation fills the gap; it never overwrites a run's own answer.

    A run knows whose account sent the number. Whoever happens to read the buyer's history
    afterwards is the weaker fact, and must not replace it.
    """
    from sqlalchemy import select as _select

    from app.server.domain.states import OfferState
    from app.server.infra.models import Offer, SellerAccount

    with session_scope() as session:
        seed_buyers(session)
        session.add(SellerAccount(phone="10000000000", authorized=True, active=True, label="ran"))
        session.add(SellerAccount(phone="20000000000", authorized=True, active=True, label="read"))
        session.flush()

    with session_scope() as session:
        ran, read = session.scalars(_select(SellerAccount).order_by(SellerAccount.id)).all()
        buyer = get_buyer(session, BUYER)
        session.add(
            Offer(
                account_phone=PHONE,
                buyer_id=buyer.id,
                seller_account_id=ran.id,
                state=OfferState.SETTLED,
                dry_run=False,
            )
        )
        session.flush()
        reconciliation.ingest(session, buyer, [CREDITED], seller_account_id=read.id)
        ran_id = ran.id

    with session_scope() as session:
        offer = session.scalar(_select(Offer).where(Offer.account_phone == PHONE))
        assert offer.seller_account_id == ran_id, "the run's own account must win"
