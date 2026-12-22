# ruff: noqa: F811 — see the import of `delivery` below
"""A number for sale that a buyer already has is put to a person (**D263**).

The import holds such a number back and no door dials one that is not for sale (**D140**). One
that was in stock and *sellable* before its receipt was read was asked about by nobody: a run
dials what is for sale, and can offer it to another buyer. The owner asked for the check on
2026-12-23, and for a question before any number is moved.

Held here: the check finds it for a sale, a receipt of our own run and a receipt read in the
buyer's chat; it moves nothing by itself; a person's *Set aside* files it as the import does, and
their *Keep for sale* is their word until the buyer says something newer.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_a_number_already_sold_is_held_back import _a_sale, _an_open_receipt
from test_a_receipt_read_in_the_chat_holds_the_number_back import (
    BEGAN,
    PAID,
    RECEIVED,
    REFUSED,
    _the_chat_says,
)
from test_the_same_dead_session_is_not_imported_twice import delivery  # noqa: F401
from test_verify_does_not_dial_a_number_a_buyer_has import OURS, THEIRS, _bulk

from app.server.api.routes import accounts as doors
from app.server.api.schemas import WithABuyerKeep, WithABuyerRequest
from app.server.domain.errors import BuyersNumberError
from app.server.domain.states import AccountDisposition, AccountEventKind, Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Sale
from app.server.schema import ensure_schema
from app.server.services import audit, inventory, notifications, with_a_buyer

HOW = ("sale", "receipt", "chat")


@pytest.fixture(autouse=True)
def _a_database():
    ensure_schema()


def _in_stock(*, has_it: str | None = "chat", state: Availability = Availability.SELLABLE) -> None:
    """Both numbers in stock first, and the buyer's word about ``THEIRS`` read after."""
    with session_scope() as session:
        for phone in (THEIRS, OURS):
            session.add(
                Account(phone=phone, availability=state, country_iso="PT", vault_path=phone)
            )
    if has_it == "chat":
        _the_chat_says(RECEIVED)
    elif has_it is not None:
        with session_scope() as session:
            _a_sale(session, THEIRS) if has_it == "sale" else _an_open_receipt(session, THEIRS)


def _found() -> list[str]:
    with session_scope() as session:
        return [row.account.phone for row in with_a_buyer.proposal(session)]


def _account(phone: str) -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        session.expunge(account)
        return account


def _shown() -> dict[str, str]:
    """What the list says of each number now: the buyer's word a person reads before answering."""
    with session_scope() as session:
        rows = doors.with_a_buyer_proposal(session=session, _="maria").accounts
        return {row.phone: row.evidence for row in rows}


def _set_aside(*phones: str) -> dict:
    with session_scope() as session:
        asked = WithABuyerRequest(phones=list(phones))
        return doors.with_a_buyer_set_aside(asked, session=session, actor="maria")


def _keep(shown: dict[str, str]) -> dict:
    with session_scope() as session:
        asked = WithABuyerKeep(accounts=[{"phone": p, "evidence": e} for p, e in shown.items()])
        return doors.with_a_buyer_keep(asked, session=session, actor="maria")


# ------------------------------------------------------------------------ what it finds


@pytest.mark.parametrize("how", HOW)
def test_it_finds_the_number_and_moves_nothing(how: str):
    _in_stock(has_it=how)

    with session_scope() as session:
        answer = doors.with_a_buyer_proposal(session=session, _="maria")

    (row,) = answer.accounts
    assert row.phone == THEIRS and row.phone_masked != THEIRS
    assert row.buyer and row.buyer in row.why, "who has it"
    assert row.at is not None, "since when"
    assert _account(THEIRS).availability is Availability.SELLABLE, "moved without being asked"


@pytest.mark.parametrize("words", [(RECEIVED, REFUSED), ()])
def test_a_number_no_buyer_has_is_not_asked_about(words):
    _in_stock(has_it=None)
    if words:
        _the_chat_says(*words)

    assert _found() == []


@pytest.mark.parametrize(
    "state", [Availability.QUARANTINED, Availability.HELD, Availability.OFFERED, Availability.SOLD]
)
def test_only_numbers_for_sale_are_asked_about(state: Availability):
    """The others are not for sale, and the doors refuse them already."""
    _in_stock(state=state)

    assert _found() == []


def test_a_deleted_account_is_not_asked_about():
    _in_stock()
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == THEIRS))
        account.deleted_at = utcnow()

    assert _found() == []


def test_a_stock_larger_than_one_question_is_read_to_its_end(monkeypatch):
    """SQLite takes a limited number of values in one question, so a large stock is asked in lots."""
    monkeypatch.setattr(with_a_buyer, "_AT_ONCE", 1)
    for first, second in ((OURS, THEIRS), (THEIRS, OURS)):
        with session_scope() as session:
            session.query(Account).delete()
            session.add_all(
                Account(phone=phone, availability=Availability.SELLABLE, vault_path=phone)
                for phone in (first, second)
            )
        if first == OURS:
            _the_chat_says(RECEIVED)
        assert _found() == [THEIRS]


def test_the_bell_says_it_and_leads_to_the_question():
    _in_stock()

    with session_scope() as session:
        (notice,) = [
            n for n in notifications.collect(session) if n["key"] == "for_sale_with_a_buyer"
        ]

    assert notice["count"] == 1 and notice["phones"] == [THEIRS]
    assert notice["to"] == "/inventory?review=with-a-buyer"


# ----------------------------------------------------------------------- set it aside


@pytest.mark.parametrize("how", HOW)
def test_set_aside_files_it_as_the_import_does(how: str):
    _in_stock(has_it=how)

    answer = _set_aside(THEIRS)

    account = _account(THEIRS)
    assert answer == {"changed": [THEIRS], "skipped": []}
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is None, "it has no fate: the number is the buyer's, not dead"
    assert "D140" in account.notes and "maria" in account.notes
    assert _account(OURS).availability is Availability.SELLABLE
    assert _found() == []
    with pytest.raises(BuyersNumberError), session_scope() as session:
        inventory.refuse_dial(inventory.get_account(session, THEIRS))


def test_set_aside_keeps_the_note_that_was_there():
    _in_stock()
    with session_scope() as session:
        inventory.get_account(session, THEIRS).notes = "bought with the May lot\n"

    _set_aside(THEIRS)

    first, second = _account(THEIRS).notes.splitlines()
    assert first == "bought with the May lot"
    assert "Set aside by maria" in second


def test_a_number_that_changed_since_the_list_was_drawn_is_left_out():
    """The list on the screen can be a minute old: a run may hold the number by now, or the buyer
    may have given it back."""
    _in_stock()
    _the_chat_says(REFUSED, began=BEGAN + timedelta(hours=5))

    answer = _set_aside(THEIRS, OURS)

    assert answer["changed"] == []
    assert [skip["phone"] for skip in answer["skipped"]] == [THEIRS, OURS]
    assert _account(THEIRS).availability is Availability.SELLABLE


@pytest.mark.parametrize("what", ["aside", "keep"])
def test_a_number_a_run_takes_in_that_moment_stays_the_runs(what: str, monkeypatch):
    """Claimed after the books were read and before the answer was written: the run is selling it,
    and settles its state itself."""
    _in_stock()
    shown = _shown()
    read_the_books = with_a_buyer.proposal

    def and_a_run_claims_it(session):
        found = read_the_books(session)
        with session_scope() as the_runs:
            inventory.get_account(the_runs, THEIRS).availability = Availability.OFFERED
        return found

    monkeypatch.setattr(with_a_buyer, "proposal", and_a_run_claims_it)

    answer = _set_aside(THEIRS) if what == "aside" else _keep(shown)

    assert answer["changed"] == [] and [s["phone"] for s in answer["skipped"]] == [THEIRS]
    account = _account(THEIRS)
    assert account.availability is Availability.OFFERED and not account.notes


# ------------------------------------------------------------------------ keep it for sale


@pytest.mark.parametrize("how", ["receipt", "chat"])
def test_keep_is_a_persons_word_and_is_not_asked_again(how: str):
    _in_stock(has_it=how)

    assert _keep(_shown()) == {"changed": [THEIRS], "skipped": []}

    assert _account(THEIRS).availability is Availability.SELLABLE
    assert _found() == []
    with session_scope() as session:
        (trail,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "account.kept_for_sale")
        )
        assert trail.entity_id == THEIRS and trail.actor == "maria"


def test_keep_is_refused_while_a_sale_of_it_stands():
    """No run offers it to anybody else while the sale stands, whatever a person answers here
    (**D140**). *Kept for sale* would be untrue, and would take the only notice of it away."""
    _in_stock(has_it="sale")

    answer = _keep(_shown())

    assert answer["changed"] == []
    assert "refused" in answer["skipped"][0]["reason"]
    assert _found() == [THEIRS]

    with session_scope() as session:
        session.scalar(select(Sale).where(Sale.account_phone == THEIRS)).rejected_at = utcnow()
    assert _found() == [], "and marking that sale refused is what frees it"


def test_a_newer_word_of_the_buyer_asks_again():
    """Written before the answer and read after it: the person had not seen it."""
    _in_stock()
    _keep(_shown())

    _the_chat_says(PAID, began=utcnow() - timedelta(minutes=5), applied=False)

    assert _found() == [THEIRS]


def test_an_answer_to_an_old_list_is_not_filed_over_what_the_buyer_said_since():
    _in_stock()
    shown = _shown()
    _the_chat_says(PAID, began=utcnow() - timedelta(minutes=5), applied=False)

    answer = _keep(shown)

    assert answer["changed"] == []
    assert "since" in answer["skipped"][0]["reason"]
    assert _found() == [THEIRS]


def test_a_number_a_person_released_is_not_asked_about():
    """Released by hand after the receipt was read: that is the person's word already (D140)."""
    _in_stock(state=Availability.QUARANTINED)

    _bulk("release")

    assert _account(THEIRS).availability is Availability.SELLABLE, "the premise"
    assert _found() == []


def test_a_receipt_read_after_the_release_is_asked_about_however_old_it_is():
    """The books of a new PC are rebuilt from the chats, so the receipts are read after the stock.
    Whoever released the number could not know of this one."""
    _in_stock(has_it=None, state=Availability.HELD)
    _bulk("release")
    assert _account(THEIRS).availability is Availability.SELLABLE, "the premise"

    _the_chat_says(RECEIVED, began=BEGAN)

    assert _found() == [THEIRS]


def test_a_release_by_the_app_is_nobodys_word():
    _in_stock(state=Availability.QUARANTINED)
    with session_scope() as session:
        inventory.set_availability(
            session,
            inventory.get_account(session, THEIRS),
            Availability.SELLABLE,
            actor="scheduler",
        )

    assert _found() == [THEIRS]


def test_what_a_person_does_with_it_otherwise_is_not_their_word():
    """Clearing its chats, or ending its other devices, says nothing about who has the number."""
    _in_stock()
    with session_scope() as session:
        audit.account_event(
            session,
            account_id=inventory.get_account(session, THEIRS).id,
            kind=AccountEventKind.SCRUBBED,
            from_state=Availability.SELLABLE.value,
            to_state=Availability.SELLABLE.value,
            actor="operator",
        )

    assert _found() == [THEIRS]


def test_closing_the_drawer_of_a_hand_sale_is_nobodys_word():
    _in_stock()
    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.RELEASED,
            from_state="offered",
            to_state="sellable",
            actor="operator",
        )

    assert _found() == [THEIRS]


def test_a_real_import_then_a_receipt_ends_at_the_same_question(delivery: Path):
    """From the delivery on: taken in, proved, put on sale, and then the chat is read."""
    from test_the_same_dead_session_is_not_imported_twice import _import

    _import(delivery)
    with session_scope() as session:
        for account in session.scalars(select(Account)):
            account.availability = Availability.SELLABLE
    assert _found() == []

    _the_chat_says(RECEIVED)

    assert _found() == [THEIRS]
    _set_aside(THEIRS)
    assert _account(THEIRS).availability is Availability.QUARANTINED
    assert _account(THEIRS).disposition is not AccountDisposition.DEAD


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("set-aside", {"phones": [THEIRS]}),
        ("keep", {"accounts": [{"phone": THEIRS, "evidence": "x"}]}),
    ],
)
def test_both_answers_need_the_permission_to_change_the_stock(path: str, body: dict):
    from fastapi.testclient import TestClient

    from app.server.main import create_app
    from app.server.services import api_keys

    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    def status(*scopes: str) -> int:
        with session_scope() as session:
            token = api_keys.mint(session, name=f"k{len(scopes)}", scopes=list(scopes)).token
        headers = {"x-requested-with": "tg-sell", "x-api-key": token}
        url = f"/api/v1/accounts/with-a-buyer:{path}"
        return client.post(url, headers=headers, json=body).status_code

    assert status("imports.run") == 403
    assert status("inventory.write") == 200
