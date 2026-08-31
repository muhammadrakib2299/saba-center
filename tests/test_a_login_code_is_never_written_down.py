"""A login code never reaches the database, and is handed over exactly once.

The code *is* the account: anyone holding it while the buyer is mid-sign-in can take the number.
It used to travel back to the browser inside ``tasks.result`` — a JSON column, on disk, served by
``GET /tasks/{id}``, and purged by nothing — so every code ever read for a hand-sale was still
recoverable from `app.db`. The automated path had been careful about this since §83; the manual
path quietly did the opposite.

Now the reader leaves it in memory, the task row says only that one arrived, and an audited POST
takes it once.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AuditEvent, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import login_codes
from app.server.services.importing import Importer
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE = "34600333214"
CODE = "12345"  # what the fake account's service chat hands over
CSRF = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def ready(client: TestClient, data_dir: Path, tmp_path: Path):
    """An unlocked app, one sellable account, and a fake Telegram holding a code."""
    login_codes.reset()
    fake = FakeGateway()
    set_gateway(fake)
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    yield client
    set_gateway(None)
    login_codes.reset()


def _read_a_code(client: TestClient) -> dict:
    task = client.post(f"/api/v1/accounts/{PHONE}/login-code", json={}, headers=CSRF).json()
    run_once()
    return client.get(f"/api/v1/tasks/{task['id']}").json()


def test_the_task_result_says_a_code_arrived_but_never_what_it_was(ready) -> None:
    finished = _read_a_code(ready)

    assert finished["result"]["code_available"] is True
    assert "code" not in finished["result"], "the digits are not a task result"
    assert CODE not in str(finished), "and are nowhere in what the endpoint returns"


def test_no_login_code_is_left_anywhere_in_the_task_table(ready) -> None:
    _read_a_code(ready)

    with session_scope() as session:
        stored = [str(task.result) for task in session.scalars(select(Task))]

    assert all(CODE not in blob for blob in stored), "nothing on disk carries the code"


def test_the_code_is_revealed_once_and_then_gone(ready) -> None:
    _read_a_code(ready)

    first = ready.post(f"/api/v1/accounts/{PHONE}/login-code/reveal", headers=CSRF)
    assert first.status_code == 200
    assert first.json()["value"] == CODE

    again = ready.post(f"/api/v1/accounts/{PHONE}/login-code/reveal", headers=CSRF)
    assert again.status_code == 404, "shown once; a second reader gets nothing"


def test_revealing_is_audited_without_the_value(ready) -> None:
    _read_a_code(ready)
    ready.post(f"/api/v1/accounts/{PHONE}/login-code/reveal", headers=CSRF)

    with session_scope() as session:
        row = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "account.login_code_revealed")
        )

    assert row is not None, "that it was revealed is on the record"
    assert CODE not in str(row.after), "what it was is not"


def test_a_held_code_ages_out(ready, monkeypatch) -> None:
    """A code nobody asked for within the window is a code nobody is going to use."""
    monkeypatch.setattr(login_codes, "HOLD_SECONDS", 0)
    login_codes.stash(PHONE, CODE)

    assert login_codes.take(PHONE) is None
    assert (
        ready.post(f"/api/v1/accounts/{PHONE}/login-code/reveal", headers=CSRF).status_code == 404
    )


def test_a_second_read_replaces_the_first_code(ready) -> None:
    """When the buyer asks again, the newest code is the only valid one."""
    login_codes.stash(PHONE, "11111")
    login_codes.stash(PHONE, "22222")

    assert login_codes.take(PHONE) == "22222"
    assert login_codes.take(PHONE) is None
