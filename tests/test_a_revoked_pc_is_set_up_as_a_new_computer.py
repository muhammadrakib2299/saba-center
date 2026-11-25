"""A PC the website revoked is set up as a new computer, and the person is told so (the sign-in
review's SI5, **D246**).

The Admin Portal can revoke one member's installation of Saba Center (the website's HB-14). The
website keeps an installation per account and key, and a revoked one opens nothing again:
*"This computer's access to Saba Center was revoked. Sign in again to set it up as a new
computer."* But this app made a new key only when its file was missing or unreadable, and every
sign-in, on the form and through the browser, proved the same key. So the member could never
sign in on that PC again, and every try ended at the code screen with an instruction that could
not work; the only way out was deleting ``installation.key`` by hand.

Now a refusal for a revoked installation sets the key aside and makes a new one, drops this
installation's copy of the vault's key (sealed with the old key's device secret), and says
so. The next sign-in proves the new key, which the website registers as a new computer, for the
owner and the staff to see. The website answers it as ``FORBIDDEN``, the code a switched-off
account gets too, and only its words tell the two apart; a code of its own
(``INSTALLATION_REVOKED``) is read as well, for the day it has one.

These tests sign in through ``tests/fake_center.py``, which answers as the website's gateway
does.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fake_center import sign_in_as_the_owner
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.infra import installation_key
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, LoginEvent
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, installation_vault
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "Passw0rd-Test1"
R = "http://127.0.0.1:8765/api/v1/auth/device/callback"
SECRET = "the-windows-own-secret"

_this_test: dict[str, Any] = {}


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


def _restart() -> None:
    _this_test.clear()
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


@pytest.fixture
def fake(center_gateway):
    return center_gateway


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _sign_in(client: TestClient, code: str | None) -> httpx.Response:
    body = {"identifier": OWNER, "password": PASSWORD}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def _signed_in_then_out(fake) -> TestClient:
    """The first sign-in on this PC, on the form, a PIN chosen; then *Sign out*. This
    installation's copy of the vault's key stays, so the browser can sign in next."""
    client = _client()
    sign_in_as_the_owner(client, fake, HEADERS, email=OWNER, password=PASSWORD)
    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    with session_scope() as session:
        assert installation_vault.ready(session)
    return client


def _failures() -> list[str]:
    with session_scope() as session:
        rows = session.scalars(select(LoginEvent.reason).where(LoginEvent.identifier == OWNER))
        return [reason for reason in rows if reason]


def _copy_kept() -> bool:
    with session_scope() as session:
        return installation_vault.ready(session)


@pytest.mark.parametrize("code", ["FORBIDDEN", "INSTALLATION_REVOKED"])
def test_a_revoked_pc_is_set_up_anew_and_the_next_code_signs_in(fake, code) -> None:
    client = _signed_in_then_out(fake)
    revoked_key = installation_key.thumbprint()
    fake.revoke(OWNER, revoked_key)
    fake.revoked_with = code

    refused = _sign_in(client, fake.code(OWNER))

    assert refused.status_code == 403
    assert refused.json()["code"] == "auth.installation_revoked"
    detail = refused.json()["detail"]
    assert "revoked" in detail and "new computer" in detail
    # Set up as a new computer: a key of its own, and no copy sealed with the old one.
    assert installation_key.thumbprint() != revoked_key
    assert not _copy_kept()
    # Written down, not counted: nothing about it was a guess.
    assert _failures() == ["installation_revoked"]
    with session_scope() as session:
        assert session.scalar(
            select(AuditEvent).where(AuditEvent.action == "installation.key_replaced")
        )

    # What the sentence said is now true: the next code signs in, as a new computer.
    again = _sign_in(client, fake.code(OWNER))
    assert again.status_code == 200, again.text
    assert any(s.jkt == installation_key.thumbprint() for s in fake.live_sessions(OWNER))


def test_a_switch_that_is_off_keeps_the_key(fake) -> None:
    """Only a revoked installation makes a new key: a switch that is off is about the account."""
    client = _signed_in_then_out(fake)
    key = installation_key.thumbprint()
    fake.members[OWNER].switched_on = False

    refused = _sign_in(client, fake.code(OWNER))

    assert refused.json()["code"] == "auth.not_switched_on"
    assert installation_key.thumbprint() == key
    assert _copy_kept()


def test_a_revoked_pc_signing_in_through_the_browser_is_sent_to_the_form(fake) -> None:
    _signed_in_then_out(fake)
    revoked_key = installation_key.thumbprint()
    fake.revoke(OWNER, revoked_key)

    with session_scope() as session:
        started = auth.begin_device_sign_in(
            session, redirect_uri=R, keep=False, window_secret=SECRET
        )
    challenge = parse_qs(urlsplit(started.authorize_url).query)["code_challenge"][0]
    code = fake.device_code(OWNER, challenge, redirect_uri=R, jkt=revoked_key)
    with session_scope() as session:
        auth.finish_device_sign_in(
            session,
            state=started.state,
            code=code,
            error="",
            client_ip="127.0.0.1",
            user_agent="test",
        )

    # Said as what it is, not as *declined in the browser* after the person clicked Allow.
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("failed", "revoked")
    assert installation_key.thumbprint() != revoked_key
    # The browser cannot sign a new computer in: the next sign-in is the form's.
    assert not _copy_kept()
    session_now = _client().get("/api/v1/auth/session").json()
    assert session_now["browser_sign_in_ready"] is False


# ------------------------------------------- everybody else on the PC, after the key is replaced

MEMBER = "member@example.test"
THEIRS = "Member-Passw0rd2"


def test_the_others_on_the_pc_end_cleanly_at_the_next_check_and_stay_ended(fake) -> None:
    """The key is the PC's, and a revocation is one account's (the second review of the sign-in
    work). Replacing it for the member whose installation was revoked leaves everybody else's
    session and kept sign-in bound to the old key: the website refuses their next refresh as a
    proof by another key. They must end here as signed out, with the reason, once, and not as an
    exception or a check that fails every few minutes for ever."""
    from app.server.services import center_keepalive

    fake.member(MEMBER, THEIRS, display_name="Sam Member")
    owner = _client()
    sign_in_as_the_owner(owner, fake, HEADERS, email=OWNER, password=PASSWORD)
    member = _client()
    kept = member.post(
        "/api/v1/auth/login",
        json={
            "identifier": MEMBER,
            "password": THEIRS,
            "code": fake.code(MEMBER),
            "remember": True,
        },
        headers=HEADERS,
    )
    assert kept.json()["authenticated"] is True, kept.text
    old_key = installation_key.thumbprint()

    # The Admin Portal revokes the owner's installation, and the owner signs in again.
    fake.revoke(OWNER, old_key)
    assert _sign_in(_client(), fake.code(OWNER)).json()["code"] == "auth.installation_revoked"
    assert installation_key.thumbprint() != old_key

    with session_scope() as session:
        first = center_keepalive.run(session)
    with session_scope() as session:
        again = center_keepalive.run(session)

    assert first["signed_out"] == 2, first  # the owner's old session too: it was the old key's
    assert again == {"checked": 0, "online": 0, "offline": 0, "signed_out": 0}, "asked for ever"
    state = member.get("/api/v1/auth/session").json()
    assert state["authenticated"] is False
    assert state["kept_sign_in"] is None, "a PIN would bring back what the website refused"
    with session_scope() as session:
        reasons = {
            event.entity_id: (event.after or {}).get("reason")
            for event in session.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.center_signed_out")
            )
        }
    assert set(reasons.values()) == {"center_invalid_token"}, reasons
    # What the website keeps meanwhile (D246): the member's session there, bound to the old key,
    # which nothing here can prove now, so nothing here can end it either.
    assert fake.live_sessions(MEMBER)
