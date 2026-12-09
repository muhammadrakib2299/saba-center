"""D257: every account a desk imports goes to the hub, never this PC alone (the owner, 2026-12-09:
"when user import the accounts files, the all accounts files must be save in server database,
don't keep them locally only").

Sending them was a Site Settings switch (D235), on by default; a desk that turned it off, or
imported before D235, kept those accounts to itself for good. Held here, on the desk's own
database -- the sending itself is `test_a_team_import_goes_to_the_hub.py`'s, against the hub:

- **no switch**: nothing a person sets stops it, only a developer's environment;
- **what was imported before is caught up**: its accounts still here, never one sold, set
  aside, sent already, waiting already or held under a lease from the hub;
- **at most every few minutes**, and the scheduler's minute asks for it.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.server import jobs
from app.server.config import get_settings
from app.server.domain.states import AccountDisposition, Availability, ImportItemOutcome
from app.server.infra.db import session_scope
from app.server.infra.models import (
    Account,
    HubLease,
    HubUpload,
    HubUploadedAccount,
    ImportItem,
    ImportRun,
)
from app.server.schema import ensure_schema
from app.server.services import app_settings, hub_mode, hub_upload


@pytest.fixture(autouse=True)
def desk(monkeypatch):
    ensure_schema()
    assert get_settings().server_mode is False
    monkeypatch.setattr(hub_upload, "_caught_up_at", None)


def numbers(count: int, start: int = 0) -> list[str]:
    return [f"88017{n:08d}" for n in range(start, start + count)]


def imported_before(phones: list[str], *, source: str = "C:/work/old") -> int:
    """An import that finished before sending was always on: no upload was written down."""
    with session_scope() as session:
        run = ImportRun(source_path=source, found_pairs=len(phones), imported=len(phones))
        session.add(run)
        session.flush()
        for phone in phones:
            session.add(
                ImportItem(import_id=run.id, phone=phone, outcome=ImportItemOutcome.IMPORTED)
            )
            session.add(
                Account(
                    phone=phone,
                    import_id=run.id,
                    vault_path=f"vault/{phone}",
                    availability=Availability.SELLABLE,
                )
            )
        return int(run.id)


def catch_up(*, force: bool = True) -> list[int]:
    with session_scope() as session:
        return hub_upload.catch_up(session, force=force)


def waiting(import_id: int) -> list[str] | None:
    with session_scope() as session:
        row = session.scalar(select(HubUpload).where(HubUpload.import_id == import_id))
        return None if row is None else list(row.phones)


def test_sending_has_no_switch_a_person_can_leave_off() -> None:
    assert hub_upload.enabled() is True
    assert "send_imports_to_the_hub" not in app_settings.BY_KEY
    # A row a desk kept from when it was a switch is not read.
    with session_scope() as session:
        assert all(
            each["key"] != "send_imports_to_the_hub" for each in app_settings.describe(session)
        )


def test_only_a_developers_environment_turns_it_off(monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_SEND_IMPORTS_TO_THE_HUB", "false")
    get_settings.cache_clear()
    assert hub_upload.enabled() is False
    made = imported_before(numbers(2))
    assert catch_up() == []
    assert waiting(made) is None


def test_an_import_from_before_is_caught_up() -> None:
    phones = numbers(3)
    made = imported_before(phones)

    assert catch_up() == [made]
    assert waiting(made) == phones
    # Written down once: the next look finds it has its upload.
    assert catch_up() == []


def test_only_what_is_still_here_and_never_sent_goes() -> None:
    sold, set_aside, sent, leased, kept = numbers(5, start=10)
    made = imported_before([sold, set_aside, sent, leased, kept])
    with session_scope() as session:
        for account in session.scalars(select(Account).where(Account.phone.in_([sold, set_aside]))):
            if account.phone == sold:
                account.availability = Availability.SOLD
            else:
                account.availability = Availability.QUARANTINED
                account.disposition = AccountDisposition.BANNED
        session.add(
            HubUploadedAccount(phone=sent, upload_id=0, batch_id=str(uuid.uuid4()), position=0)
        )
        session.add(
            HubLease(
                lease_id=str(uuid.uuid4()),
                account_id=str(uuid.uuid4()),
                fencing=1,
                state="live",
                phone=leased,
            )
        )

    assert catch_up() == [made]
    assert waiting(made) == [kept]


def test_an_import_with_nothing_left_to_send_writes_nothing_down() -> None:
    (sold,) = numbers(1, start=20)
    made = imported_before([sold])
    with session_scope() as session:
        session.scalar(
            select(Account).where(Account.phone == sold)
        ).availability = Availability.SOLD

    assert catch_up() == []
    assert waiting(made) is None


def test_what_came_from_the_hub_is_not_caught_up() -> None:
    made = imported_before(numbers(2, start=30), source=str(hub_mode._inbox() / "a-lease"))
    assert catch_up() == []
    assert waiting(made) is None


def test_it_looks_at_most_every_few_minutes(monkeypatch) -> None:
    first = imported_before(numbers(1, start=40))
    assert catch_up(force=False) == [first]
    second = imported_before(numbers(1, start=41))
    assert catch_up(force=False) == [], "looked a moment ago"

    monkeypatch.setattr(
        hub_upload, "_caught_up_at", hub_upload._caught_up_at - hub_upload.CATCH_UP_SECONDS
    )
    assert catch_up(force=False) == [second]


def test_the_schedulers_minute_catches_up_and_gives_the_hub_turn() -> None:
    made = imported_before(numbers(2, start=50))
    with session_scope() as session:
        assert jobs._has_a_turn(session, "hub_sync") is True
    assert waiting(made) == numbers(2, start=50)
