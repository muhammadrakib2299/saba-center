"""A loopback address is not an identity, so it must not carry a lockout.

Phase 7.4. Brute force was answered per name **and per address** — sensible on a server, and a
self-inflicted denial of service here. This app answers on 127.0.0.1 and nowhere else: §186
made the host check cover every route and §193 removed the one flag that could turn it off. So
``ip`` is always the same string, and five failures typed into one browser tab locked *every*
browser on the machine out of *every* account, for the full lockout window.

What the per-address bucket was defending against does not exist on this surface. Anything that
can reach 127.0.0.1 is already running on the operator's own machine, where it has the database
file, the vault directory and the session cookies without ever meeting the sign-in form. The
per-**identifier** lockout is the real guard and it stays: it is what makes guessing one
person's password expensive, and it is written onto the user row so it survives a restart.

The address bucket is removed rather than special-cased. A first attempt skipped it only for
addresses that parse as loopback, and the suite caught that immediately: the test client
reports its host as ``testclient``, which is not an address at all -- and neither is a
forwarded name. A guard whose correctness depends on recognising every spelling of "here" is
a guard waiting to be wrong. It earns its place back the day this app listens somewhere else.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server.infra.db import session_scope
from app.server.infra.models import User
from app.server.services import auth
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_SECOND_PASSWORD = "Crew-Pass-2026-x2"


def _unlock(client: TestClient) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _claim(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "Rakib",
            "email": "rakib@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
            "full_name": "Md Rakib",
        },
        headers=CSRF,
    )
    assert response.status_code == 200, response.text


def _login(client: TestClient, identifier: str, password: str):
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password, "passphrase": TEST_PASSPHRASE},
        headers=CSRF,
    )


def _second_person(client: TestClient) -> str:
    """A colleague on the same PC, so there is somebody else to be locked out."""
    response = client.post(
        "/api/v1/users",
        json={
            "username": "Adip",
            "email": "adip@example.com",
            "phone": "+44 7911 123457",
            "password": TEST_SECOND_PASSWORD,
            "full_name": "Adip Mahmud",
            "role": "member",
        },
        headers=CSRF,
    )
    assert response.status_code in (200, 201), response.text
    return "Adip"


def test_failing_on_one_account_does_not_lock_another(client, data_dir) -> None:
    """The whole point. One tab guessing at the owner must not shut a colleague out."""
    _unlock(client)
    _claim(client)
    other = _second_person(client)

    limit = int(auth.app_settings.value("login_max_failures"))
    for _ in range(limit + 2):
        _login(client, "Rakib", "wrong-password-entirely")

    response = _login(client, other, TEST_SECOND_PASSWORD)
    assert response.status_code == 200, (
        f"a second person on the same loopback address was locked out: {response.text}"
    )


def test_the_account_being_guessed_is_still_locked(client, data_dir) -> None:
    """The guard that matters is untouched — and it is written onto the user row, so it
    survives a restart rather than living only in this process."""
    _unlock(client)
    _claim(client)

    limit = int(auth.app_settings.value("login_max_failures"))
    for _ in range(limit + 1):
        _login(client, "Rakib", "wrong-password-entirely")

    refused = _login(client, "Rakib", TEST_OWNER_PASSWORD)
    assert refused.status_code >= 400, "the guessed account must still be shut"

    with session_scope() as session:
        user = session.query(User).filter(User.username == "Rakib").one()
    assert user.locked_until is not None
