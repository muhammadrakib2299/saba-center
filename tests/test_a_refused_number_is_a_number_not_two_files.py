"""Dead stock, as numbers — and now as **rows**.

**D41** took custody of every readable pair, let Telegram decide, and deleted the row of anything
it refused. Right for every total the operator reads, and it left a population with no screen: the
only place those numbers appeared was the Imports page's *Dead & broken* list, one line per
**artefact** — a `.session` and a `.json` each, so thirty-eight refused numbers read as
seventy-six filenames with no country and nothing to sort by. A *Refused* view on Inventory fixed
the shape by reading the quarantine table.

**D69** fixed the cause. The operator, on 2026-09-10, with both tabs open: *"Telegram answered
dead: Telegram holds no authorisation — that means session dead. This two pages meaning same
things, so combine them and remove the refused."* They did mean the same thing, and one of them
was a whole second table because the row it should have been a column of had been deleted.

So a refusal now sets the account aside instead — `quarantined`, `disposition = dead` (or
`banned`), Telegram's own sentence in the note, the pair still in the vault — which is precisely
what an operator setting a number aside by hand produces (**D42**). One bucket, one vocabulary,
and every screen that could already filter, sort, search and page accounts gets these for free.

These tests pin what replaced the second table, and the two ways a number leaves the bucket.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Liveness, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, QuarantineItem
from app.server.services import inventory
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "34600555111"


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


@pytest.fixture()
def refused(data_dir):
    """One account Telegram refused, through the one door that refuses them."""
    with session_scope() as session:
        account = Account(
            phone=PHONE,
            liveness=Liveness.UNKNOWN,
            availability=Availability.UNVERIFIED,
            country_iso="es",
            vault_path=str(data_dir / "vault" / "accounts" / PHONE),
            device_fingerprint={},
        )
        session.add(account)
        session.flush()
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram holds no authorisation",
        )
    return PHONE


# ------------------------------------------------------------------ one number, one row


def test_a_refusal_is_one_row_not_two_files(refused) -> None:
    """The whole point of the change. Two files were two lines; a number is one row."""
    with session_scope() as session:
        rows = session.scalars(select(Account).where(Account.phone == PHONE)).all()
        assert len(rows) == 1
        # And nothing is filed per artefact any more: the pair stays where the row points.
        assert session.scalars(select(QuarantineItem)).all() == []


def test_it_lands_where_the_operator_puts_a_dead_number_by_hand(refused) -> None:
    """`quarantined` + `disposition=dead` is what the sell-by-hand drawer's *Dead or deleted*
    writes (**D42**), so the Dead tab needs no second source and no second vocabulary."""
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DEAD


def test_telegrams_own_words_are_on_the_row(refused) -> None:
    with session_scope() as session:
        note = inventory.get_account(session, PHONE).notes or ""
    assert note == "Telegram answered dead: Telegram holds no authorisation"


def test_a_ban_is_its_own_fate(data_dir) -> None:
    with session_scope() as session:
        account = Account(
            phone="34600555222",
            liveness=Liveness.UNKNOWN,
            availability=Availability.UNVERIFIED,
            vault_path=str(data_dir / "vault" / "accounts" / "34600555222"),
            device_fingerprint={},
        )
        session.add(account)
        session.flush()
        result = inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.BANNED_ACCOUNT,
            result="banned",
        )
        assert result["disposition"] == "banned"
        assert account.disposition is AccountDisposition.BANNED


# ------------------------------------------------------------------ the screens


def test_the_dead_tab_answers_with_the_accounts_query(client, refused) -> None:
    """No endpoint of its own. `GET /accounts?disposition=dead` already filters, sorts, searches
    and pages — which is most of what the removed table had to reimplement."""
    _unlock(client)
    body = client.get("/api/v1/accounts?disposition=dead", headers=CSRF).json()
    assert [row["phone"] for row in body["items"]] == [PHONE]
    assert body["items"][0]["notes"] == "Telegram answered dead: Telegram holds no authorisation"


def test_the_refused_endpoint_is_gone(client, refused) -> None:
    """It answered a question the accounts query now answers, from a table that no longer
    learns about refusals. A second door to one answer is how the two screens drifted apart."""
    _unlock(client)
    assert client.get("/api/v1/accounts/refused", headers=CSRF).status_code == 404


def test_a_refused_number_is_not_sellable_stock(client, refused) -> None:
    """What **D41** was actually for, and it still holds: `quarantined` is outside every
    sellable count, so nothing that was fixed in August comes back in September."""
    _unlock(client)
    stats = client.get("/api/v1/accounts/stats", headers=CSRF).json()
    assert stats["by_availability"].get("sellable", 0) == 0
    assert stats["by_disposition"]["dead"] == 1
    assert stats["ready"] == 0


# ------------------------------------------------------------------ the way out


def test_the_operator_can_put_it_back(client, refused) -> None:
    """*Release* is the same button it is for every other set-aside account, and it clears the
    fate — the row was never special, which is the point of folding it in here."""
    _unlock(client)
    response = client.post(
        "/api/v1/accounts/bulk",
        json={"action": "release", "phones": [PHONE]},
        headers=CSRF,
    )
    assert response.status_code == 200, response.text
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        assert account.availability is not Availability.QUARANTINED
        assert account.disposition is None
