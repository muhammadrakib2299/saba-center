"""The pre-scan and the import give one number for one folder.

Found on 2026-12-26 (``todo.md`` §52, 8). One number in two folders was *2 new*, and then one
taken in and one already held. A dead session sent again was a *re-import*, and then *already
held*. A ``.json`` that came late for an account built without one was *already held*, and then
*completed*. A number deleted from Inventory was *new*, and then *already held*. The person who
presses *Import* has read the first number.
"""

from __future__ import annotations

import pytest
from a_pair import import_folder, key_of, pair, run_of, session_file, sidecar_file
from sqlalchemy import select

from app.server.domain.states import QuarantineReason
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import inventory
from app.server.services.importing import preview

ONE, TWO = "19998887770", "19998887111"


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    made = tmp_path / "delivery"
    made.mkdir()
    yield made
    secret_box.lock()


def _both(folder) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """``(taken in, already held, held aside)`` as the pre-scan says it, and as it went."""
    seen = preview(folder, check_proxies=False)
    said = (
        seen.new,
        seen.duplicates,
        seen.orphans + seen.incomplete + seen.unreadable + seen.two_numbers,
    )
    run = run_of(import_folder(folder))
    return said, (run.imported, run.duplicates_skipped, run.quarantined)


def _refused(phone: str) -> None:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        account.verify_result = "dead"
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram no longer knows this session's key",
            actor="worker",
        )


def test_one_number_in_two_folders(folder):
    pair(folder / "BD", ONE)
    pair(folder / "again", ONE)
    pair(folder / "BD", TWO)
    said, went = _both(folder)
    assert said == went == (2, 1, 0)


def test_two_halves_in_two_folders(folder):
    """No other ``.json`` to borrow from, so the first half waits and the second completes it."""
    session_file(folder / "a" / f"{ONE}.session", key_of(ONE))
    sidecar_file(folder / "b" / f"{ONE}.json", ONE)
    said, went = _both(folder)
    assert said == went == (1, 0, 0)


def test_a_dead_session_sent_again(folder):
    pair(folder, ONE)
    import_folder(folder)
    _refused(ONE)
    said, went = _both(folder)
    assert said == went == (0, 1, 0)


def test_a_fresh_session_for_a_dead_number(folder):
    pair(folder, ONE)
    import_folder(folder)
    _refused(ONE)
    session_file(folder / f"{ONE}.session", bytes(range(256)))
    said, went = _both(folder)
    assert said == went == (1, 0, 0)


def test_a_json_that_comes_late(folder, tmp_path):
    session_file(folder / f"{ONE}.session", key_of(ONE))
    pair(folder, TWO)
    import_folder(folder)
    late = tmp_path / "late"
    sidecar_file(late / f"{ONE}.json", ONE)
    said, went = _both(late)
    assert said == went == (1, 0, 0)


def test_a_json_that_comes_twice(folder, tmp_path):
    pair(folder, ONE)
    import_folder(folder)
    late = tmp_path / "late"
    sidecar_file(late / f"{ONE}.json", ONE)
    said, went = _both(late)
    assert said == went == (0, 1, 0)


def test_a_number_deleted_from_inventory(folder):
    pair(folder, ONE)
    import_folder(folder)
    with session_scope() as session:
        session.scalar(select(Account).where(Account.phone == ONE)).deleted_at = utcnow()
    said, went = _both(folder)
    assert said == went == (0, 1, 0)
