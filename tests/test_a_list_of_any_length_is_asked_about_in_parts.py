"""Work that gave up, files set aside and numbers a buyer has are asked about in parts.

SQLite takes 32,766 values in one question. A health scan of 40,000 accounts that gives up leaves
as many dead tasks, and the list of them named every account at once: the Lanes tab was then an
error, on the day it is needed. The same for a bulk answer to files set aside (``todo.md`` §50).
"""

from __future__ import annotations

import pytest
from test_a_large_inventory_is_counted_by_groups import a_database_that_takes_few_names

from app.server.api.routes.imports import list_dead_tasks
from app.server.api.routes.selling import overview
from app.server.api.schemas import SellOverviewRequest
from app.server.domain.states import (
    Availability,
    QuarantineReason,
    RunState,
    TaskState,
)
from app.server.infra import db
from app.server.infra.db import session_scope
from app.server.infra.models import (
    Account,
    Buyer,
    Offer,
    QuarantineItem,
    Sale,
    SellRun,
    Task,
)
from app.server.schema import ensure_schema
from app.server.services import importing, ledger, live, notifications, selling, with_a_buyer

#: One statement binds its other values too, so the parts are shorter than the ceiling.
FEW = 60
MANY = 3 * FEW


@pytest.fixture(autouse=True)
def _short_parts(monkeypatch):
    ensure_schema()
    monkeypatch.setattr(db.in_parts, "__defaults__", (20,))


def _accounts() -> list[Account]:
    return [
        Account(
            phone=f"57300123{n:04d}",
            vault_path=f"57300123{n:04d}",
            country_iso="CO",
            availability=Availability.SELLABLE,
        )
        for n in range(MANY)
    ]


def test_the_work_that_gave_up_is_listed_however_much_there_is() -> None:
    with session_scope() as session:
        accounts = _accounts()
        session.add_all(accounts)
        session.flush()
        session.add_all(
            Task(kind="verify_account", state=TaskState.DEAD, account_id=a.id) for a in accounts
        )
        phones = {a.phone for a in accounts}
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        listed = list_dead_tasks(session=session, _="operator")
    assert {row.phone for row in listed} == phones


def test_any_number_of_files_set_aside_is_answered_at_once() -> None:
    reason = next(iter(QuarantineReason))
    with session_scope() as session:
        items = [
            QuarantineItem(reason=reason, filename=f"{n}.json", stored_path="x")
            for n in range(MANY)
        ]
        session.add_all(items)
        session.flush()
        ids = [item.id for item in items]
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        assert len(importing.resolve_quarantine(session, ids=ids[:-1])) == MANY - 1
    with session_scope() as session:
        left = session.get(QuarantineItem, ids[-1])
        assert left is not None and left.resolved_at is None


def test_any_number_of_accounts_a_buyer_has_is_put_to_a_person(monkeypatch) -> None:
    with session_scope() as session:
        session.add_all(_accounts())

    def everybody(_session, phones, **_):
        return {p: ledger.SoldBefore(phone=p, buyer_id=1, buyer_name="B", at=None) for p in phones}

    monkeypatch.setattr(ledger, "sold_before", everybody)
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        found = with_a_buyer.proposal(session)
        assert len(found) == MANY
        assert [f.account.id for f in found] == sorted(f.account.id for f in found)


def _phones_in_stock() -> list[str]:
    with session_scope() as session:
        accounts = _accounts()
        session.add_all(accounts)
        return [a.phone for a in accounts]


def _a_buyer(session) -> int:
    buyer = Buyer(key="b", display_name="B", bot_handle="@b")
    session.add(buyer)
    session.flush()
    return buyer.id


def test_the_bell_finds_the_page_for_any_number_of_accounts() -> None:
    phones = _phones_in_stock()
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        assert notifications._inventory_for(session, phones) == "/inventory?availability=sellable"


def test_any_number_of_ticked_accounts_is_priced() -> None:
    phones = _phones_in_stock()
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        asked = SellOverviewRequest(phones=phones[1:])
        answer = overview(asked, session=session, _="operator")
    assert answer.sellable_total == MANY - 1


def test_the_answers_a_first_sync_brings_reach_the_runs_they_belong_to() -> None:
    with session_scope() as session:
        buyer = _a_buyer(session)
        run = SellRun(buyer_id=buyer, state=RunState.COMPLETED, offered=0, dry_run=False)
        session.add(run)
        session.flush()
        offers = [
            Offer(buyer_id=buyer, account_phone=f"57300123{n:04d}", run_id=run.id, dry_run=False)
            for n in range(MANY)
        ]
        session.add_all(offers)
        session.flush()
        ids, run_id = [o.id for o in offers], run.id
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        assert selling.follow_late_verdicts(session, ids) == [run_id]


def test_the_live_stream_says_every_sale_that_moved() -> None:
    from app.server.infra.db import utcnow

    with session_scope() as session:
        buyer = _a_buyer(session)
        session.add_all(
            Sale(buyer_id=buyer, account_phone=f"57300123{n:04d}", price_cents=45)
            for n in range(MANY)
        )
    with session_scope() as session:
        cursor = live.open_cursor(session)
        for sale in session.query(Sale):
            sale.verified_at = utcnow()
    with a_database_that_takes_few_names(FEW), session_scope() as session:
        moved = [e for e in live.poll(session, cursor) if e["type"] == "sale.updated"]
    assert len(moved) == MANY and {e["state"] for e in moved} == {"verified"}
