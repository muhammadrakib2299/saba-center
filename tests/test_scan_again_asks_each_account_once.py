"""*Scan again* pressed three times is one check of each account, and the report says who is shared.

Found on 2026-12-26 (``todo.md`` §52, 9 and 1). Each press queued a check of every account of the
import, with nothing asked about the ones still waiting: three presses on an import of 500 were
1,500 dials, one after another, of sessions that had just answered.

And the import's report did not say that accounts are shared: eleven of the owner's first
fourteen had another device signed in, and the page had no word of it.
"""

from __future__ import annotations

import pytest
from a_pair import import_folder, pair
from sqlalchemy import func, select, update

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import app_settings, importing

NUMBERS = ("19998887770", "19998887111", "19998887222")
AN_EXIT = {"proxy_type": "socks5", "addr": "proxy.example.com", "port": 1080}


@pytest.fixture
def run(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    folder = tmp_path / "delivery"
    for phone in NUMBERS:
        pair(folder, phone, proxy=AN_EXIT)
    yield import_folder(folder)
    secret_box.lock()


def _again(run: int) -> dict:
    with session_scope() as session:
        return importing.schedule_scan(session, run, verify=True, proxies=True, rerun=True)


def _waiting(kind: str) -> int:
    with session_scope() as session:
        return session.scalar(
            select(func.count(Task.id)).where(Task.kind == kind, Task.state == TaskState.PENDING)
        )


def test_three_presses_are_one_check_of_each(run):
    first, second, third = _again(run), _again(run), _again(run)
    assert _waiting("verify_account") == len(NUMBERS)
    assert _waiting("check_proxies") == 1
    assert (first["verify_queued"], first["already_queued"]) == (3, 0)
    assert (second["verify_queued"], second["already_queued"]) == (0, 3)
    assert third == second


def test_one_that_has_been_answered_is_asked_again(run):
    _again(run)
    with session_scope() as session:
        done = session.scalar(select(Task.id).where(Task.kind == "verify_account").limit(1))
        session.execute(update(Task).where(Task.id == done).values(state=TaskState.DONE))
    said = _again(run)
    assert (said["verify_queued"], said["already_queued"]) == (1, 2)


def test_one_being_given_a_fresh_exit_is_not_asked_beside_it(run):
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == NUMBERS[0]))
        session.add(
            Task(kind="reproxy_and_verify", payload={"phone": account.phone}, account_id=account.id)
        )
    said = _again(run)
    assert (said["verify_queued"], said["already_queued"]) == (2, 1)


def test_the_report_counts_the_accounts_another_device_is_signed_in_to(run):
    with session_scope() as session:
        assert importing.scan_status(session, run)["shared"] == 0
        for phone, devices in zip(NUMBERS, (2, 0, 1), strict=True):
            session.execute(
                update(Account).where(Account.phone == phone).values(other_sessions=devices)
            )
    with session_scope() as session:
        assert importing.scan_status(session, run)["shared"] == 2


def test_the_setting_says_when_the_other_devices_are_signed_out():
    """**D57**: the hourly pass does it, not only the hand-over. The screens said *right before*."""
    said = app_settings.BY_KEY["sole_possession_before_handover"].description
    assert "hour" in said
    assert "Clear all data" in said
