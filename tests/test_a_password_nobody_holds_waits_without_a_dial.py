"""A number whose cloud password nobody here holds waits in 2FA Waiting from the moment it lands,
without a dial (todo.md §3).

Every pair used to land *unverified* and wait for the import's health scan to dial it, even when
the registrator's own file already said a password stands and it was not handed over
(`twofa_protected`), or that the session was saved at the password wall and never signed in
(`twofa_state: wall_only`). For those, the dial could only spend a connection — and until the
§2a fix it filed the wall sessions **dead**: 23 of the 36 dead in the operator's import #13.

The operator's rules (2026-10-07): such a number goes straight to 2FA Waiting with no health check;
a pair that *carries* its password is verified and sold exactly as before.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import inventory
from app.server.services.importing import Importer, schedule_scan
from tests.conftest import make_pair, make_session_file, make_sidecar

PROTECTED = "447911000011"  # the registrator says a password stands, and kept it
WALL = "447911000012"  # saved at the password wall: never signed in
HELD = "447911000013"  # the password came with the number
PLAIN = "447911000014"  # no password at all


@pytest.fixture()
def fake(data_dir):
    gateway = FakeGateway()
    set_gateway(gateway)
    yield gateway
    set_gateway(None)


@pytest.fixture()
def imported(fake, tmp_path: Path):
    folder = tmp_path / "delivery"
    make_pair(folder, PROTECTED, twofa_protected=True)
    make_pair(folder, WALL, twofa_state="wall_only")
    make_pair(folder, HELD, twoFA="pw-held-2026")
    make_pair(folder, PLAIN)
    for phone in (PROTECTED, WALL, HELD, PLAIN):
        fake.set_account(phone, outcome=VerifyOutcome.ALIVE)
    return Importer().run(folder)


def _row(phone: str) -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        session.expunge(account)
        return account


def _scan(report) -> dict[str, int]:
    """The import's own health scan, run to the end the way the worker runs it."""
    with session_scope() as session:
        scan = schedule_scan(session, report.import_id, verify=True, proxies=False)
    ran = 0
    while worker.run_once(owner="test") and ran < 50:
        ran += 1
    return scan


def test_a_password_nobody_holds_is_in_2fa_waiting_the_moment_it_lands(imported) -> None:
    for phone in (PROTECTED, WALL):
        row = _row(phone)
        assert row.availability is Availability.LOCKED_2FA, phone
        assert row.liveness is Liveness.UNKNOWN, "nothing has dialled it, so nothing is known"

    with session_scope() as session:
        waiting, _total = inventory.list_accounts(
            session, inventory.AccountFilter(twofa_waiting=True), page=1, page_size=50
        )
        assert {row.phone for row in waiting} == {PROTECTED, WALL}


def test_the_import_does_not_dial_it(imported, fake) -> None:
    scan = _scan(imported)

    dialled = {phone for call, phone in fake.calls if call == "whoami"}
    assert PROTECTED not in dialled and WALL not in dialled, "the 2FA health check is gone"
    assert scan["verify_queued"] == 2
    with session_scope() as session:
        verifies = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
        assert {task.payload["phone"] for task in verifies} == {HELD, PLAIN}


def test_a_password_that_came_with_the_number_is_verified_and_sold_as_before(
    imported, fake
) -> None:
    _scan(imported)

    held = _row(HELD)
    assert held.availability is Availability.SELLABLE
    assert held.twofa_password_enc is not None, "the password a buyer will ask for is kept"
    assert _row(PLAIN).availability is Availability.SELLABLE


def test_the_password_standing_is_reset_and_the_wall_is_not(imported) -> None:
    """What 2FA Waiting is for: the hourly sweep starts Telegram's seven-day reset for a password
    that stands — and never for a wall, whose session was never signed in to ask for one."""
    from app.server.services import cloud_password

    with session_scope() as session:
        cloud_password.sweep(session)
        resets = session.scalars(select(Task).where(Task.kind == "reset_cloud_password")).all()
        assert [task.payload.get("phone") for task in resets] == [PROTECTED]


def test_a_dead_number_re_imported_behind_a_password_waits_too(fake, tmp_path: Path) -> None:
    """The §273 path — a number filed dead, handed over again — follows the same rule."""
    source = tmp_path / "delivery"
    make_pair(source, PROTECTED)
    Importer().run(source)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PROTECTED))
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.DEAD
        account.liveness = Liveness.DEAD

    fresh = tmp_path / "delivery2"
    make_session_file(fresh / f"{PROTECTED}.session")
    make_sidecar(fresh / f"{PROTECTED}.json", PROTECTED, twofa_protected=True)
    report = Importer().run(fresh)

    assert report.imported == 1
    row = _row(PROTECTED)
    assert row.availability is Availability.LOCKED_2FA
    assert row.disposition is None, "the dead fate is the old session's, not this one's"


def test_the_health_scan_reports_them_as_decided_not_pending(imported) -> None:
    """Never dialled is not *waiting to be dialled*: their place is decided, and the scan says
    *cloud password* for them and finishes — rather than holding them as pending for ever."""
    from app.server.services.importing import scan_status

    _scan(imported)
    with session_scope() as session:
        status = scan_status(session, imported.import_id)

    assert status["outcomes"] == {"alive": 2, "needs_2fa": 2}
    assert status["pending"] == 0
    assert status["checked"] == status["total"] == 4
