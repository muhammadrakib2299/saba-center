"""Swapping the connected Telegram account must not leave the old one's takings as yours.

The operator removed one Telegram account and connected another. The Buyers page then read:

    TG-LioN | API      Sales  263 · $174.65      Their balance  ·  31 accts

Both numbers were right. They were about different accounts. 263 is every sale this
installation has ever recorded with that buyer — including 615 earned through an account that
had just been deleted — and 31 is what the buyer itself says about the account now connected.

Keeping the old sales is deliberate, and correct. ``sellers.delete_account`` says so:

    Sales it took part in stay: a run or an offer is the ledger's fact, and loses only its
    pointer to this account.

What was missing is the ability to *tell them apart afterwards*. ``ingest`` is handed the
account whose history it reads, stamps it on the message and on the balance, and then called
``_apply`` without it — so every reconstructed offer was anonymous, and 882 of them on the
operator's machine carried no ``seller_account_id`` at all.

These tests hold the repaired shape: the sale records who earned it, a live run's own answer
is never overwritten, deleting an account leaves the money but drops it out of *this
account's* figures, and both populations stay separately reportable.
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Offer, Sale, SellerAccount
from app.server.services import reconciliation, sellers
from app.server.services.buyers import get_buyer, seed_buyers

HEADERS = {"X-Requested-With": "tg-sell"}

#: Verbatim from the ninety-day transcript — wording this parser has actually been shown.
#: TG GET names the amount in its own credit, so these book at a real price.
CREDITED = (
    "🎉 Congratulations, the number +380964802015 has been verified and 0.70$ has been "
    "added to your account ✅"
)
SECOND = CREDITED.replace("380964802015", "380964802099")
PHONE = "380964802015"


def unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def connect(session, phone: str, label: str) -> SellerAccount:
    row = SellerAccount(phone=phone, authorized=True, active=True, label=label)
    session.add(row)
    session.flush()
    return row


def test_the_old_account_s_sales_stay_but_stop_counting_as_yours(client, data_dir) -> None:
    """The whole scenario, end to end: sell through one account, swap, sell through another."""
    unlock(client)

    with session_scope() as session:
        seed_buyers(session)
        old = connect(session, "10000000000", "the old one")
        old_id = old.id

    # One sale earned through the account that is about to go.
    with session_scope() as session:
        reconciliation.ingest(
            session, get_buyer(session, "tg_get2"), [CREDITED], seller_account_id=old_id
        )

    with session_scope() as session:
        assert (
            session.scalar(select(Offer).where(Offer.account_phone == PHONE)).seller_account_id
            == old_id
        )

    # It counts as ours while the account is still connected.
    with session_scope() as session:
        assert (
            session.scalar(
                select(Sale).where(reconciliation.earned_here(), Sale.account_phone == PHONE)
            )
            is not None
        )

    # The operator removes that Telegram account and connects a different one.
    with session_scope() as session:
        sellers.delete_account(session, "10000000000")
        connect(session, "20000000000", "the new one")

    with session_scope() as session:
        sale = session.scalar(select(Sale).where(Sale.account_phone == PHONE))
        assert sale is not None, "the money stays on the books — that is the ledger's fact"
        assert (
            session.scalar(
                select(Sale).where(reconciliation.earned_here(), Sale.account_phone == PHONE)
            )
            is None
        ), "but it is no longer this account's trading"

    # The Sales page can now ask for either population, and they do not disagree.
    everything = client.get("/api/v1/sales").json()
    mine = client.get("/api/v1/sales", params={"seller": "here"}).json()
    assert everything["total"] == 1
    assert mine["total"] == 0

    summary = client.get("/api/v1/sales/summary").json()
    assert summary["count"] == 1
    assert summary["elsewhere_count"] == 1, "the page needs this to explain the difference"

    narrowed = client.get("/api/v1/sales/summary", params={"seller": "here"}).json()
    assert narrowed["count"] == 0
    assert narrowed["gross_cents"] == 0


def test_the_buyers_page_reports_both_populations(client, data_dir) -> None:
    """263 beside "31 accts" was two true numbers about different accounts, labelled the same."""
    unlock(client)

    with session_scope() as session:
        seed_buyers(session)
        gone = connect(session, "10000000000", "gone")
        gone_id = gone.id
    with session_scope() as session:
        reconciliation.ingest(
            session, get_buyer(session, "tg_get2"), [CREDITED], seller_account_id=gone_id
        )
    with session_scope() as session:
        sellers.delete_account(session, "10000000000")
        here = connect(session, "20000000000", "here")
        here_id = here.id
    with session_scope() as session:
        reconciliation.ingest(
            session, get_buyer(session, "tg_get2"), [SECOND], seller_account_id=here_id
        )

    row = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "tg_get2")
    assert row["sales_count"] == 2, "all time keeps both"
    assert row["sales_count_here"] == 1, "this account earned one of them"
    assert row["revenue_cents"] == 140
    assert row["revenue_cents_here"] == 70


def test_a_machine_that_never_swapped_sees_no_difference(client, data_dir) -> None:
    """The common case must not grow a distinction it has no use for."""
    unlock(client)

    with session_scope() as session:
        seed_buyers(session)
        only = connect(session, "10000000000", "only")
        only_id = only.id
    with session_scope() as session:
        reconciliation.ingest(
            session, get_buyer(session, "tg_get2"), [CREDITED], seller_account_id=only_id
        )

    row = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "tg_get2")
    assert row["sales_count"] == row["sales_count_here"] == 1
    assert row["revenue_cents"] == row["revenue_cents_here"] == 70
    # With nothing on the other side, the Sales page hides the choice entirely.
    assert client.get("/api/v1/sales/summary").json()["elsewhere_count"] == 0


def test_a_reused_row_id_cannot_inherit_the_old_account_s_sales(client, data_dir) -> None:
    """The trap under all of this, and the reason NULL beats a dangling id.

    `seller_accounts.id` is an INTEGER PRIMARY KEY, so SQLite hands a deleted row's id to the
    next insert. If an offer kept pointing at the id of an account that had been deleted, the
    very next account connected could be given that same id and silently inherit its
    predecessor's sales — the operator's books quietly gaining someone else's trading, with
    nothing anywhere recording that it had happened.

    `delete_account` therefore clears the pointer rather than leaving it dangling, exactly as
    it already did for runs and channel posts.
    """
    unlock(client)

    with session_scope() as session:
        seed_buyers(session)
        first = connect(session, "10000000000", "first")
        first_id = first.id
    with session_scope() as session:
        reconciliation.ingest(
            session, get_buyer(session, "tg_get2"), [CREDITED], seller_account_id=first_id
        )
    with session_scope() as session:
        sellers.delete_account(session, "10000000000")
        second = connect(session, "20000000000", "second")
        # The heart of it: the new account really has been given the old one's id.
        assert second.id == first_id, "SQLite reused the row id, which is the whole hazard"

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.seller_account_id is None, "the pointer must be dropped, not left dangling"

    row = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "tg_get2")
    assert row["sales_count"] == 1, "the sale is still on the books"
    assert row["sales_count_here"] == 0, "but the new account did not inherit it"
