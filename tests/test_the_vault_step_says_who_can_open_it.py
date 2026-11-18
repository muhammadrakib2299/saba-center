"""The vault step says who can open the vault.

Found on the server, 2026-11-17. The first person to sign in there became its owner and held
the only copy of the vault's key. Their session ended and the vault shut with it. The second
person was accepted by the sign-in server, has no copy, and was shown the vault step — which
asked for the vault key and said nothing else. They did not have it (it is shown once, to
whoever makes the vault), tried five times, and asked how to recover it. What would have
opened the vault was the first person signing in, and nothing on the screen said so.

So a sign-in stopped at the vault step is told **who can open it**: the people whose own
sign-in does, by name. Only that sign-in is told — it has just been proven by the sign-in
server, password and code — and nobody is told an address.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
FIRST = "first.person@example.test"
SECOND = "second.person@example.test"
THIRD = "third.person@example.test"
PASSWORD = "a-team-passw0rd"

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    secrets_mod._machine_pepper.cache_clear()
    yield
    _restart()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def team(center_gateway):
    center_gateway.member(FIRST, PASSWORD, display_name="Pat First")
    center_gateway.member(SECOND, PASSWORD)  # no name at the sign-in server
    center_gateway.member(THIRD, PASSWORD, display_name="Sam Third")
    return center_gateway


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _restart() -> None:
    """Every session gone and the vault shut, as after the process starts again."""
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _browser() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _through_the_proxy() -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    return client


def _sign_in(client: TestClient, fake, email: str) -> httpx.Response:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": PASSWORD, "code": fake.code(email)},
        headers=HEADERS,
    )


def _session(client: TestClient) -> dict:
    return client.get("/api/v1/auth/session").json()


def _change(email: str, **values: object) -> None:
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == email.lower()))
        assert user is not None
        for name, value in values.items():
            setattr(user, name, value)


def _the_first_person_made_the_vault(fake, browser: TestClient | None = None) -> TestClient:
    browser = browser or _browser()
    answer = _sign_in(browser, fake, FIRST)
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    return browser


# ------------------------------------------------------------------ what was missing


def test_a_person_stopped_at_the_vault_step_is_told_whose_sign_in_opens_it(team) -> None:
    """The evening of 2026-11-17, in order: one person made the vault, their session ended, and
    the next person in met a screen that asked for a key they had never been given."""
    _the_first_person_made_the_vault(team)
    _restart()
    browser = _browser()

    answer = _sign_in(browser, team, SECOND)

    assert answer.status_code == 200, answer.text
    stopped = answer.json()
    assert (stopped["authenticated"], stopped["vault_required"]) == (False, True)
    assert stopped["vault_openers"] == ["Pat First"]
    # And on the reload of the gate, which reads `/auth/session` with the waiting sign-in's
    # cookie and nothing else.
    assert _session(browser)["vault_openers"] == ["Pat First"]


def test_nobody_is_told_an_address(team) -> None:
    """A name says who to ask. An address is somebody's sign-in name, and the screen that
    shows it is one a person reaches before they are in."""
    first = _the_first_person_made_the_vault(team)
    assert _sign_in(_browser(), team, SECOND).json()["authenticated"] is True  # a copy for them
    assert _session(first)["authenticated"] is True
    _restart()
    browser = _browser()

    answer = _sign_in(browser, team, THIRD)

    # The second person has no name at the sign-in server: the part before the `@`, no more.
    assert answer.json()["vault_openers"] == ["Pat First", "second.person"]
    for said in (answer.text, browser.get("/api/v1/auth/session").text):
        assert FIRST not in said
        assert SECOND not in said
        assert "@" not in "".join(answer.json()["vault_openers"])


def test_the_person_themself_is_not_named(team) -> None:
    """Somebody whose own copy is behind — their password changed where this PC could not see
    it — is at the same step. They are told who *else* can open it."""
    first = _the_first_person_made_the_vault(team)
    assert _sign_in(_browser(), team, SECOND).json()["authenticated"] is True
    assert _session(first)["authenticated"] is True
    _restart()
    team.members[SECOND].password = "a-changed-passw0rd"
    browser = _browser()

    answer = browser.post(
        "/api/v1/auth/login",
        json={
            "identifier": SECOND,
            "password": "a-changed-passw0rd",
            "code": team.code(SECOND),
        },
        headers=HEADERS,
    )

    assert answer.json()["vault_required"] is True
    assert answer.json()["vault_openers"] == ["Pat First"]


def test_only_a_sign_in_that_would_open_it_is_named(team) -> None:
    """Not a person switched off here, not one who was deleted, and not one whose copy is
    behind their password: asking any of them to sign in would open nothing."""
    first = _the_first_person_made_the_vault(team)
    assert _sign_in(_browser(), team, SECOND).json()["authenticated"] is True
    assert _session(first)["authenticated"] is True

    def openers() -> list[str]:
        _restart()
        return _sign_in(_browser(), team, THIRD).json()["vault_openers"]

    assert openers() == ["Pat First", "second.person"]
    _change(SECOND, active=False)
    assert openers() == ["Pat First"]
    _change(SECOND, active=True, deleted_at=utcnow())
    assert openers() == ["Pat First"]
    _change(FIRST, password_changed_at=utcnow())
    # Nobody's sign-in opens it now. The screen says so (`gateFace.test.mjs`): the vault key.
    assert openers() == []


# ------------------------------------------------------------------ who is not told


def test_nobody_but_the_waiting_sign_in_is_told(team) -> None:
    _the_first_person_made_the_vault(team)
    _restart()
    waiting = _browser()
    assert _sign_in(waiting, team, SECOND).json()["vault_openers"] == ["Pat First"]

    another_browser = _session(_browser())

    assert another_browser["vault_required"] is False
    assert another_browser["vault_openers"] == []
    # A made-up id for a waiting sign-in is nobody's.
    guessing = _browser()
    guessing.cookies.set("tgsell_pending", "not-a-waiting-sign-in", path="/api")
    assert _session(guessing)["vault_openers"] == []


def test_a_sign_in_that_is_not_stopped_is_told_nothing(team) -> None:
    """With the vault open there is no step to explain: the first person, and a second one who
    arrives while it is open and is given their own copy on the way in."""
    first = _the_first_person_made_the_vault(team)
    assert _session(first)["vault_openers"] == []

    second = _sign_in(_browser(), team, SECOND).json()

    assert (second["authenticated"], second["vault_required"]) == (True, False)
    assert second["vault_openers"] == []


def test_once_the_step_is_over_the_names_are_gone(team) -> None:
    """Starting over throws the waiting sign-in away, and what it was told with it."""
    _the_first_person_made_the_vault(team)
    _restart()
    browser = _browser()
    assert _sign_in(browser, team, SECOND).json()["vault_openers"] == ["Pat First"]

    browser.post("/api/v1/auth/logout", headers=HEADERS)

    assert _session(browser)["vault_openers"] == []


# ------------------------------------------------------------------ on a server


def test_on_a_server_the_waiting_sign_in_is_told_and_a_stranger_is_not(server, team) -> None:
    """Where it happened. The person stopped there is on the internet like everybody else, and
    what tells them apart is the sign-in they have just passed (**D125** is unchanged: an
    unauthenticated caller at the public address is told nothing about the room)."""
    _the_first_person_made_the_vault(team, _through_the_proxy())
    _restart()
    waiting = _through_the_proxy()

    answer = _sign_in(waiting, team, SECOND)

    assert answer.status_code == 200, answer.text
    assert answer.json()["vault_openers"] == ["Pat First"]
    assert _session(waiting)["vault_openers"] == ["Pat First"]
    # Still masked for them, as for any caller who is not signed in.
    assert (answer.json()["unlocked"], answer.json()["sessions"]) == (False, 0)

    stranger = _session(_through_the_proxy())
    assert stranger["vault_openers"] == []
    assert "Pat First" not in str(stranger)
