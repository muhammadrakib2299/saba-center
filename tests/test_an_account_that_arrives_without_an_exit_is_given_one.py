"""An account with no proxy in its file is given an exit by the import, or the page says why not.

Found on 2026-12-26 (``todo.md`` §52, 3). A pair whose ``.json`` said ``proxy: null``, and a
session whose ``.json`` was built here, were taken in, answered *no exit* and stayed there: the
import's own retry and the hourly ladder were both for *unreachable* only. An account with no exit
is never dialled (**D99**), so nothing followed until a person gave each one an exit by hand. And
the pre-scan said *this pair would dial over your own IP*, which is the one thing that does not
happen.
"""

from __future__ import annotations

import pytest
from a_pair import import_folder, pair
from sqlalchemy import select
from test_provider_exits import _connect_nodemaven

from app.server import worker
from app.server.domain.states import Availability, Liveness, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import importing, proxy_provider

NUMBER = "5215512340001"
AN_EXIT = {
    "proxy_type": "socks5",
    "addr": "proxy.example.com",
    "port": 1080,
    "username": "someone",
    "password": "secret",
}


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    proxy_provider.reset()
    made = tmp_path / "delivery"
    made.mkdir()
    yield made
    proxy_provider.reset()
    secret_box.lock()


def _run_the_checks() -> None:
    """Every *does it sign in* the import queued, and nothing else."""
    for _ in range(5):
        with session_scope() as session:
            if not session.scalar(
                select(Task.id).where(
                    Task.kind == "verify_account", Task.state == TaskState.PENDING
                )
            ):
                return
        assert worker.run_once("w1") is True


def _exits_asked_for() -> list[tuple[str, str]]:
    with session_scope() as session:
        return [
            (task.payload["phone"], task.payload["provider"])
            for task in session.scalars(select(Task).where(Task.kind == "provider_exit_and_verify"))
        ]


def _account() -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == NUMBER))
        session.expunge(account)
        return account


def test_it_is_given_one_from_the_connected_proxy_account(folder):
    _connect_nodemaven({"sf": session_scope})
    pair(folder, NUMBER, proxy=None)
    run = import_folder(folder, verify=True)
    _run_the_checks()

    assert _exits_asked_for() == [(NUMBER, "nodemaven")]
    with session_scope() as session:
        scan = importing.scan_status(session, run)
    # The scan is not over, and *no exit* is not its answer, while one is being looked for.
    assert scan["done"] is False
    assert scan["outcomes"].get("no_exit", 0) == 0
    assert scan["retrying"] == 1


def test_with_no_proxy_account_it_waits_and_is_not_dialled(folder):
    pair(folder, NUMBER, proxy=None)
    run = import_folder(folder, verify=True)
    _run_the_checks()

    assert _exits_asked_for() == []
    account = _account()
    assert (account.liveness, account.availability) == (Liveness.UNKNOWN, Availability.UNVERIFIED)
    with session_scope() as session:
        scan = importing.scan_status(session, run)
    assert scan["done"] is True and scan["outcomes"]["no_exit"] == 1


def test_scan_again_gives_it_one_once_a_proxy_account_is_connected(folder):
    pair(folder, NUMBER, proxy=None)
    run = import_folder(folder, verify=True)
    _run_the_checks()
    _connect_nodemaven({"sf": session_scope})
    with session_scope() as session:
        importing.schedule_scan(session, run, rerun=True)
    _run_the_checks()
    assert _exits_asked_for() == [(NUMBER, "nodemaven")]


def test_an_account_with_an_exit_of_its_own_is_left_on_it(folder):
    _connect_nodemaven({"sf": session_scope})
    pair(folder, NUMBER, proxy=AN_EXIT)
    import_folder(folder)
    assert _exits_asked_for() == []


def test_its_chats_are_read_once_it_has_proved_itself_through_the_exit(folder, monkeypatch):
    """The import was asked to read the chats of every account that signs in. The one that was
    given its exit here signed in through another task, which knew nothing of that."""
    from app.server.services import provider_exits
    from app.server.services.verification import VerificationReport

    async def moved(phone, provider, *, owner="worker"):
        return VerificationReport(phone, "alive", "alive", "sellable", "signs in")

    monkeypatch.setattr(provider_exits, "move_and_verify", moved)
    _connect_nodemaven({"sf": session_scope})
    pair(folder, NUMBER, proxy=None)
    run = import_folder(folder)
    with session_scope() as session:
        importing.schedule_scan(session, run, scan_conversations=True)
    _run_the_checks()
    assert worker.run_once("w1") is True  # the exit, and the check through it

    with session_scope() as session:
        kinds = [task.kind for task in session.scalars(select(Task))]
    assert kinds.count("conversation_scan") == 1


def test_the_pre_scan_promises_no_exit_that_the_import_does_not_give(folder):
    """An account whose password is not here waits in 2FA Waiting and is not dialled, and an exit
    is looked for in the number's own country. Both were told that they would be given one."""
    _connect_nodemaven({"sf": session_scope})
    pair(folder, NUMBER, proxy=None, twofa_protected=True)
    pair(folder, "99912345678", proxy=None)  # a country no number has
    pair(folder, "12125551234", proxy=None)
    report = importing.preview(folder)
    said = {item.phone: item.proxy_detail for item in report.items}
    assert "2FA Waiting" in said[NUMBER] and "import gives it one" not in said[NUMBER]
    assert "country" in said["99912345678"] and "import gives it one" not in said["99912345678"]
    assert "import gives it one" in said["12125551234"]
    assert report.proxy_failing == 1  # the one that needs a person: no country to look in

    import_folder(folder, verify=True)
    _run_the_checks()
    assert _exits_asked_for() == [("12125551234", "nodemaven")]


@pytest.mark.parametrize("connected", [True, False])
def test_the_pre_scan_says_what_will_happen(folder, connected):
    if connected:
        _connect_nodemaven({"sf": session_scope})
    pair(folder, NUMBER, proxy=None)
    report = importing.preview(folder)
    (item,) = report.items
    assert item.proxy_code == "no_proxy"
    assert "own IP" not in item.proxy_detail
    if connected:
        assert "NodeMaven" in item.proxy_detail
        assert report.proxy_failing == 0
    else:
        assert "Connects" in item.proxy_detail
        assert report.proxy_failing == 1
