"""The vault step waits long enough to fetch the recovery key, and says until when (A8).

The review of the installed app's first run, 2026-11-25 (the vault review's A8). The vault step
asks for the recovery key, which is thirty characters kept away from the PC: in a drawer, on a
USB stick, in a file opened in Notepad. A sign-in waiting there was held for five minutes, the
time an authenticator code takes, and then dropped. The 30-second session poll, or the window
coming back into focus, put the sign-in form in the step's place with nothing said, and the
password and a new code were owed again.

The code has not waited at the server since D207, so the vault step is the only thing a proven
sign-in waits for: thirty minutes now, for the record and for the cookie that carries it, and
the session says until when so the screen can.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.server.infra import secrets as secrets_mod
from app.server.infra.db import utcnow
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
NEWCOMER = "newcomer@example.test"
PASSWORD = "a-team-passw0rd"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    secrets_mod._machine_pepper.cache_clear()
    yield
    _restart()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def team(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(NEWCOMER, PASSWORD)
    return center_gateway


def _restart() -> None:
    """Every session gone and the vault shut, as after the process starts again."""
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _browser() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _sign_in(client: TestClient, fake, email: str) -> httpx.Response:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": PASSWORD, "code": fake.code(email)},
        headers=HEADERS,
    )


def _stopped_at_the_vault_step(fake) -> tuple[TestClient, httpx.Response, str]:
    """The owner made the vault and went; the next person in has no copy of its key yet."""
    made = _sign_in(_browser(), fake, OWNER).json()
    recovery_key = made["recovery_key"]
    _restart()
    newcomer = _browser()
    answer = _sign_in(newcomer, fake, NEWCOMER)
    assert answer.json()["vault_required"] is True, answer.text
    return newcomer, answer, recovery_key


def _waited(minutes: int) -> None:
    """As if the sign-in waiting at the step had been made ``minutes`` ago."""
    for pending in auth._pending_logins.values():
        pending.created_at -= timedelta(minutes=minutes)


def test_the_step_waits_thirty_minutes_and_says_until_when(team) -> None:
    before = utcnow()
    browser, answer, _ = _stopped_at_the_vault_step(team)

    session = browser.get("/api/v1/auth/session").json()

    assert timedelta(minutes=30) == auth.PENDING_LOGIN_TTL
    # The cookie that carries the sign-in lasts as long as the sign-in does.
    assert f"Max-Age={30 * 60}" in answer.headers["set-cookie"]
    until = session["vault_pending_until"]
    assert until is not None
    moment = datetime.fromisoformat(until.replace("Z", "+00:00"))
    assert before + timedelta(minutes=30) - timedelta(seconds=1) <= moment
    assert moment <= utcnow() + timedelta(minutes=30)


def test_twenty_nine_minutes_on_the_key_still_opens_it(team) -> None:
    """Long enough to fetch the key from where it is kept, which five minutes was not."""
    browser, _, recovery_key = _stopped_at_the_vault_step(team)
    _waited(29)

    opened = browser.post("/api/v1/auth/vault", json={"passphrase": recovery_key}, headers=HEADERS)

    assert opened.status_code == 200, opened.text
    assert opened.json()["authenticated"] is True
    assert opened.json()["vault_pending_until"] is None


def test_thirty_one_minutes_on_the_step_has_ended_and_the_form_is_next(team) -> None:
    browser, _, recovery_key = _stopped_at_the_vault_step(team)
    _waited(31)

    session = browser.get("/api/v1/auth/session").json()
    late = browser.post("/api/v1/auth/vault", json={"passphrase": recovery_key}, headers=HEADERS)

    assert (session["vault_required"], session["login_required"]) == (False, True)
    assert session["vault_pending_until"] is None
    assert (late.status_code, late.json()["code"]) == (409, "resource.conflict")
    assert late.json()["detail"] == "That sign-in has expired. Enter your password again."


def test_until_when_is_told_to_the_step_and_to_nobody_else(team) -> None:
    owner = _browser()
    _sign_in(owner, team, OWNER)
    stranger = _browser()

    for client in (owner, stranger):
        assert client.get("/api/v1/auth/session").json()["vault_pending_until"] is None
