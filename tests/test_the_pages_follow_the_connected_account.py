"""The default is a connected account, and the pages that follow it follow somebody (D56).

The operator disconnected a Telegram account and connected another. The old row stayed — a
disconnect keeps the row for a reconnect — and it kept the *default* flag, so the Sales and
Buyers pages, which follow the default only while it is connected, followed nobody, fell back
to "every account", and hid the picker because only one account was connected. The Sales page
then read "Sold by this app 848" above "64 sold by this app" — three true numbers, two of them
under the same words — and nothing on either page could be scoped to the account the operator
was actually signed in as.

These tests hold the rule: a signed-out account cannot keep the default; a connecting account
adopts it when no connected one holds it; a startup repair moves a stale flag; and both pages
get per-account figures from the API, with a fourth scope for the sales traceable to nobody.
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Offer, SellerAccount
from app.server.services import reconciliation, sellers
from app.server.services.buyers import get_buyer, seed_buyers

HEADERS = {"X-Requested-With": "tg-sell"}
CREDITED = (
    "🎉 Congratulations, the number +380964802015 has been verified and 0.70$ has been "
    "added to your account ✅"
)
SECOND = CREDITED.replace("380964802015", "380964802099")
THIRD = CREDITED.replace("380964802015", "380964802077")
OLD, NEW = "10000000000", "20000000000"


def unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def connect(session, phone: str, label: str, *, default: bool = False) -> SellerAccount:
    row = SellerAccount(phone=phone, authorized=True, active=True, label=label, is_default=default)
    session.add(row)
    session.flush()
    return row


def _default_phone() -> str | None:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(True)))
        return row.phone if row else None


# --------------------------------------------------------------- the rule


def test_disconnecting_the_default_hands_it_to_a_connected_account(data_dir) -> None:
    with session_scope() as session:
        connect(session, OLD, "old", default=True)
        connect(session, NEW, "new")
    with session_scope() as session:
        sellers.disconnect(session, OLD)
    assert _default_phone() == NEW


def test_disconnecting_the_only_account_clears_the_default(data_dir) -> None:
    with session_scope() as session:
        connect(session, OLD, "old", default=True)
    with session_scope() as session:
        sellers.disconnect(session, OLD)
    assert _default_phone() is None


def test_a_connecting_account_adopts_a_default_nobody_connected_holds(data_dir) -> None:
    """Either no flag at all, or a flag on a signed-out row — both are 'nobody'."""
    with session_scope() as session:
        stale = connect(session, OLD, "old", default=True)
        stale.authorized = False
        stale.active = False
        newcomer = connect(session, NEW, "new")
        assert sellers.adopt_default(session, newcomer) is True
    assert _default_phone() == NEW


def test_a_connecting_account_leaves_a_connected_default_alone(data_dir) -> None:
    with session_scope() as session:
        connect(session, OLD, "old", default=True)
        newcomer = connect(session, NEW, "new")
        assert sellers.adopt_default(session, newcomer) is False
    assert _default_phone() == OLD


def test_startup_repairs_a_flag_left_on_a_signed_out_account(data_dir) -> None:
    """The operator's own machine on 2026-09-05, exactly."""
    with session_scope() as session:
        stale = connect(session, OLD, "old", default=True)
        stale.authorized = False
        stale.active = False
        connect(session, NEW, "new")
    with session_scope() as session:
        assert sellers.repair_default(session) == NEW
    assert _default_phone() == NEW
    with session_scope() as session:
        assert sellers.repair_default(session) is None, "idempotent"


# ------------------------------------------------------------ the pages' API


def _sell_through(session, phone: str, message: str) -> None:
    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    reconciliation.ingest(
        session, get_buyer(session, "tg_get2"), [message], seller_account_id=row.id
    )


def test_the_sales_summary_splits_the_window_by_account(client, data_dir) -> None:
    unlock(client)
    with session_scope() as session:
        seed_buyers(session)
        connect(session, OLD, "old", default=True)
        connect(session, NEW, "new")
    with session_scope() as session:
        _sell_through(session, OLD, CREDITED)
        _sell_through(session, NEW, SECOND)
        # One sale traceable to nobody: an offer with no seller at all.
        reconciliation.ingest(session, get_buyer(session, "tg_get2"), [THIRD])
        offer = session.scalar(select(Offer).where(Offer.account_phone == "380964802077"))
        offer.seller_account_id = None
    with session_scope() as session:
        sellers.disconnect(session, OLD)

    summary = client.get("/api/v1/sales/summary").json()
    by_account = {row["label"]: row for row in summary["by_account"]}
    assert by_account["old"]["count"] == 1 and by_account["old"]["authorized"] is False
    assert by_account["new"]["count"] == 1 and by_account["new"]["authorized"] is True
    assert by_account["new"]["is_default"] is True, "the disconnect handed it over"
    nobody = by_account["Not traceable to an account"]
    assert nobody["phone"] is None and nobody["count"] == 1
    assert sum(row["count"] for row in summary["by_account"]) == summary["count"] == 3

    # The split does not move when a scope is chosen — it is what the picker is drawn from.
    scoped = client.get("/api/v1/sales/summary", params={"seller": NEW}).json()
    assert scoped["count"] == 1
    assert {row["label"]: row["count"] for row in scoped["by_account"]} == {
        row["label"]: row["count"] for row in summary["by_account"]
    }

    # And the fourth scope: the sales traceable to nobody.
    assert client.get("/api/v1/sales", params={"seller": "none"}).json()["total"] == 1
    assert client.get("/api/v1/sales/summary", params={"seller": "none"}).json()["count"] == 1
    assert client.get("/api/v1/sales", params={"seller": OLD}).json()["total"] == 1
    assert client.get("/api/v1/sales", params={"seller": "here"}).json()["total"] == 2


def test_the_export_follows_the_scope(client, data_dir) -> None:
    """The file is the rows on the screen — a deleted account's sales are not smuggled in."""
    unlock(client)
    with session_scope() as session:
        seed_buyers(session)
        connect(session, OLD, "old", default=True)
        connect(session, NEW, "new")
    with session_scope() as session:
        _sell_through(session, OLD, CREDITED)
        _sell_through(session, NEW, SECOND)
    with session_scope() as session:
        sellers.delete_account(session, OLD, actor="operator")

    def rows(**params) -> int:
        text = client.get("/api/v1/sales/export.csv", params=params).text
        return len([line for line in text.splitlines()[1:] if line.strip()])

    assert rows() == 2, "no scope: the API's shape, everything"
    assert rows(seller="here") == 1, "the page's shape: the accounts the app holds"
    assert rows(seller=NEW) == 1
    assert rows(seller="none") == 1, "the deleted account's sale is still on the books"


def test_a_buyer_reports_its_sales_per_account(client, data_dir) -> None:
    unlock(client)
    with session_scope() as session:
        seed_buyers(session)
        connect(session, OLD, "old", default=True)
        connect(session, NEW, "new")
    with session_scope() as session:
        _sell_through(session, OLD, CREDITED)
        _sell_through(session, NEW, SECOND)

    row = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "tg_get2")
    assert row["sales_count"] == 2
    per = {entry["label"]: entry for entry in row["sales_by_account"]}
    assert per["old"]["sales"] == 1 and per["old"]["revenue_cents"] == 70
    assert per["new"]["sales"] == 1 and per["new"]["offers"] == 1
    assert per["old"]["authorized"] and per["new"]["authorized"]
    assert "password" not in row and "api_hash" not in row


def test_the_words_sold_by_this_app_mean_the_source(client, data_dir) -> None:
    """`by_source` is about how a sale came to be on the books, never about which account."""
    unlock(client)
    with session_scope() as session:
        seed_buyers(session)
        connect(session, NEW, "new", default=True)
    with session_scope() as session:
        _sell_through(session, NEW, CREDITED)
    summary = client.get("/api/v1/sales/summary", params={"seller": NEW}).json()
    assert summary["by_source"] == {"buyer_history": 1}
    assert summary["count"] == 1
