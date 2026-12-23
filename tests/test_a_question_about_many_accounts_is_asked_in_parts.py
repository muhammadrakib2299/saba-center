"""A question about many accounts is asked in parts (D264).

SQLite takes 32,766 names in one question (999 before 3.32). A list with one entry for each
account, number or exit is therefore a question that stops being answered when the inventory
grows past that, and it stops on the day the inventory is largest. The places a list like
that was found are held in the files that test what those places are for; the three here
have no other home. Each is asked about 1,100 accounts with the ceiling lowered to 999.
"""

from __future__ import annotations

from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    _schema,  # noqa: F401 — the fixture
    a_database_that_takes_few_names,
)

from app.server.domain.states import Availability, ImportItemOutcome, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, ImportRun, Task
from app.server.services import hub_upload, proxy_provider, unreachable

MANY = 1100


def accounts_with_a_dial_waiting() -> tuple[list[int], set[int]]:
    """``MANY`` accounts; every third has a proof of sign-in queued."""
    with session_scope() as session:
        accounts = [
            Account(phone=f"1222{index:07d}", vault_path=f"vault/{index}") for index in range(MANY)
        ]
        session.add_all(accounts)
        session.flush()
        waiting = set()
        for index, account in enumerate(accounts):
            if index % 3 == 0:
                session.add(
                    Task(kind="verify_account", account_id=account.id, state=TaskState.PENDING)
                )
                waiting.add(account.id)
            elif index % 3 == 1:  # one that is over does not count
                session.add(
                    Task(kind="verify_account", account_id=account.id, state=TaskState.DONE)
                )
        return [account.id for account in accounts], waiting


def test_the_unreachable_sweep_asks_which_are_being_dialled():
    ids, waiting = accounts_with_a_dial_waiting()
    with a_database_that_takes_few_names(999), session_scope() as session:
        assert unreachable._dialling(session, ids) == waiting


def test_a_provider_just_connected_asks_which_are_being_verified():
    ids, waiting = accounts_with_a_dial_waiting()
    with a_database_that_takes_few_names(999), session_scope() as session:
        assert proxy_provider._being_verified(session, ids) == waiting


def test_an_old_import_sent_to_the_hub_asks_which_numbers_are_still_here(monkeypatch):
    monkeypatch.setattr(hub_upload, "enabled", lambda: True)
    with session_scope() as session:
        run = ImportRun(source_path="C:/deliveries/old")
        session.add(run)
        session.flush()
        for index in range(MANY):
            phone = f"1221{index:07d}"
            session.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    import_id=run.id,
                    availability=Availability.SOLD if index % 10 == 0 else Availability.SELLABLE,
                )
            )
            session.add(
                ImportItem(import_id=run.id, phone=phone, outcome=ImportItemOutcome.IMPORTED)
            )
        import_id = run.id

    with a_database_that_takes_few_names(999), session_scope() as session:
        upload = hub_upload.queue(session, import_id, still_here=True)
        assert upload is not None
        assert len(upload.phones) == MANY - MANY // 10
        sold = set(
            session.scalars(select(Account.phone).where(Account.availability == Availability.SOLD))
        )
        assert not sold & set(upload.phones)
