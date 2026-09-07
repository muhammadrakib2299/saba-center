"""The front door answers this machine, and only about itself.

Six holes, found by reading the auth layer against the threat model in SECURITY.md and each
confirmed with a probe before it was closed:

* the static shell served **any file on the machine** — ``dist / "C:/x/.env"`` is ``C:\\x\\.env``
  to pathlib, and ``is_file()`` was the whole test;
* an anonymous ``POST /auth/lock`` ended every session and dropped the vault key;
* the loopback ``Host`` check guarded only the routes behind ``require_operator``, so sign-in,
  unlock, ``/health`` and the shell answered to any name a rebinding page pointed here;
* a passphrase-only session could create people and strand an installation with no owner;
* the second factor came off — or went on — with nothing but a session cookie;
* ``?from_=yesterday`` on the audit log was a 500, and the scrubber redacted the *error* code.

Each test below is the probe that found its hole, kept.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
REPO = Path(__file__).resolve().parents[1]
DIST = REPO / "app" / "web" / "dist"
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"


def _unlock(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text


def _claim(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    assert response.status_code == 200, response.text


def _raw_get(app, path: str, host: str = "127.0.0.1:8765") -> tuple[int, bytes]:
    """A request at the ASGI layer, so dot segments reach the router as sent.

    httpx collapses ``..`` before a request leaves the client, which is exactly why the hole
    survived every test written through it. uvicorn does not collapse them.
    """
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", host.encode("latin-1"))],
        "client": ("127.0.0.1", 40000),
        "server": ("127.0.0.1", 8765),
    }
    status = 0
    body = bytearray()

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = int(message["status"])
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return status, bytes(body)


# ---------------------------------------------------------------------- the shell


@pytest.mark.skipif(not (DIST / "index.html").is_file(), reason="the UI is not built here")
def test_the_shell_serves_only_what_is_inside_dist(client: TestClient) -> None:
    shell = (DIST / "index.html").read_bytes()

    # The positive case, so the check is known to be looking at the right thing.
    status, body = _raw_get(client.app, "/index.html")
    assert status == 200 and body == shell

    readme = REPO / "README.md"
    escapes = [
        f"/{readme.as_posix()}",  # drive-absolute: pathlib replaces the base with it
        "/../../../README.md",  # dot segments, as uvicorn hands them over
        "/assets/../../../../README.md",  # through the assets folder
    ]
    for path in escapes:
        status, body = _raw_get(client.app, path)
        # The shell for an unknown path, or the assets mount's own 404 — never the file.
        assert status in (200, 404), path
        assert body in (shell, b"", b"Not Found") or b"Not Found" in body, (
            f"{path} served something other than the shell"
        )
        assert b"An operator tool" not in body, f"{path} served the README"


# ------------------------------------------------------------------------ the host


def test_every_route_answers_loopback_names_only(client: TestClient) -> None:
    for path in ("/api/v1/health", "/api/v1/auth/session", "/", "/api/v1/auth/unlock"):
        method = "POST" if path.endswith("unlock") else "GET"
        response = client.request(
            method,
            path,
            headers={"Host": "evil.example", **CSRF},
            json={"passphrase": "x" * 12} if method == "POST" else None,
        )
        assert response.status_code == 403, (path, response.text)
        assert response.json()["code"] == "request.csrf"

    for host in ("127.0.0.1:8765", "localhost", "[::1]:8765", "[::1]"):
        response = client.get("/api/v1/health", headers={"Host": host})
        assert response.status_code == 200, host


def test_a_request_with_no_host_at_all_is_refused(client: TestClient) -> None:
    status, _body = _raw_get(client.app, "/api/v1/health", host="")
    assert status == 403


# ------------------------------------------------------------------------- the lock


def test_an_anonymous_lock_touches_neither_the_vault_nor_a_session(client: TestClient) -> None:
    from app.server.infra.secrets import secret_box
    from app.server.services import auth

    _unlock(client)
    _claim(client)
    assert client.get("/api/v1/me").status_code == 200
    sessions_before = len(auth.all_tokens())

    stranger = TestClient(client.app, base_url=BASE)
    response = stranger.post("/api/v1/auth/lock", headers=CSRF)
    assert response.status_code == 200

    assert secret_box.unlocked is True, "the key was dropped by a caller with no session"
    assert len(auth.all_tokens()) == sessions_before
    assert client.get("/api/v1/me").status_code == 200

    # A signed-in owner still can — that is what the button is for.
    assert client.post("/api/v1/auth/lock", headers=CSRF).json()["unlocked"] is False


# ------------------------------------------------------------------------ the people


def test_a_passphrase_session_cannot_create_people(client: TestClient) -> None:
    _unlock(client)
    response = client.post(
        "/api/v1/users",
        json={
            "username": "crew",
            "email": "crew@example.com",
            "password": TEST_OWNER_PASSWORD,
            "role": "member",
            "must_change_password": False,
        },
        headers=CSRF,
    )
    assert response.status_code == 403, response.text
    assert "owner" in response.json()["detail"]
    # Nothing was stranded: the claim that should have come first still works.
    _claim(client)
    assert client.get("/api/v1/users").status_code == 200


# --------------------------------------------------------------------- the factor


def test_a_persons_second_factor_needs_their_password(client: TestClient) -> None:
    from app.server.services import twofa

    _unlock(client)
    _claim(client)

    assert client.post("/api/v1/auth/2fa/setup", headers=CSRF).status_code == 401
    wrong = client.post("/api/v1/auth/2fa/setup", json={"password": "not-it"}, headers=CSRF)
    assert wrong.status_code == 401

    setup = client.post(
        "/api/v1/auth/2fa/setup", json={"password": TEST_OWNER_PASSWORD}, headers=CSRF
    )
    assert setup.status_code == 200, setup.text
    body = setup.json()
    confirmed = client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": body["pending_id"], "code": twofa.totp(body["secret"])},
        headers=CSRF,
    )
    assert confirmed.status_code == 200, confirmed.text

    assert client.post("/api/v1/auth/2fa/disable", headers=CSRF).status_code == 401
    assert client.get("/api/v1/auth/2fa").json()["enrolled"] is True
    off = client.post(
        "/api/v1/auth/2fa/disable", json={"password": TEST_OWNER_PASSWORD}, headers=CSRF
    )
    assert off.status_code == 200 and off.json()["enrolled"] is False


def test_an_abandoned_enrolment_expires(client: TestClient) -> None:
    from app.server.infra.db import utcnow
    from app.server.services import auth, twofa

    _unlock(client)
    _claim(client)
    setup = client.post(
        "/api/v1/auth/2fa/setup", json={"password": TEST_OWNER_PASSWORD}, headers=CSRF
    ).json()
    owner, enrolment, _expires = auth._pending_enrolments[setup["pending_id"]]
    auth._pending_enrolments[setup["pending_id"]] = (
        owner,
        enrolment,
        utcnow() - timedelta(seconds=1),
    )
    late = client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": twofa.totp(setup["secret"])},
        headers=CSRF,
    )
    assert late.status_code == 409
    assert setup["pending_id"] not in auth._pending_enrolments


# -------------------------------------------------------------------- the session


def test_polling_the_session_does_not_keep_it_alive(client: TestClient) -> None:
    from app.server.services import auth

    _unlock(client)
    _claim(client)
    (token,) = auth.all_tokens()
    before = auth._tokens[token].expires_at

    client.get("/api/v1/auth/session")
    assert auth._tokens[token].expires_at == before, "asking is not activity"

    client.get("/api/v1/me")
    assert auth._tokens[token].expires_at > before, "acting is"


def test_the_cookie_is_not_cut_off_at_the_ttl(client: TestClient) -> None:
    """The browser must keep the cookie for as long as the server keeps the session."""
    _unlock(client)
    response = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    # Two cookies come back: the session, and the pending-login one being deleted. Only the
    # session's own attributes are the question.
    session_cookie = next(
        value
        for value in response.headers.get_list("set-cookie")
        if value.startswith("tgsell_session=")
    )
    assert "max-age" not in session_cookie.lower()
    assert "expires" not in session_cookie.lower()


# ------------------------------------------------------------------ the small ones


def test_the_audit_log_refuses_a_date_it_cannot_read(client: TestClient) -> None:
    _unlock(client)
    _claim(client)
    response = client.get("/api/v1/audit", params={"from_": "yesterday"})
    assert response.status_code == 422, response.text
    assert client.get("/api/v1/audit", params={"from_": "2026-09-01T00:00:00Z"}).status_code == 200


def test_the_scrubber_keeps_the_error_code_and_hides_a_login_code() -> None:
    from app.server.infra.logging import scrub

    out = scrub(None, "", {"code": "auth.locked", "login_code": "12345", "otp": "1"})
    assert out["code"] == "auth.locked"
    assert out["login_code"] == "«redacted»"
    assert out["otp"] == "«redacted»"
