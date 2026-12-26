"""What wrong PINs cost at a locked screen stays taken when the request that took it is refused.

Found by the security audit of 2026-12-26. Five wrong PINs end the session, take this PC's copy
of the vault's key (D218) and end the sign-in the window was asked to keep (D208). All of that is
written in the request's transaction, and a wrong PIN answers with an error, which takes the
transaction back. So only what is held in memory went: the session. On the disk nothing had
happened. The copy of the key stood, one click on *Allow* in the browser let the same person back
to the same screen with five new tries, and no row said that anybody had tried.

A test that calls the service with a session of its own does not see it. These go through the
route, as the screen does.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server.domain.errors import LockedError
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, KeptSignIn, LoginEvent
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, installation_vault
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
PIN, WRONG = "24680", "13579"
CALLBACK = "http://127.0.0.1:8765/api/v1/auth/device/callback"


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


def _window(fake, *, remember: bool) -> TestClient:
    """The owner signed in at a window of their own, on this PC."""
    ensure_schema()
    window = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    answer = window.post(
        "/api/v1/auth/login",
        json={
            "identifier": OWNER,
            "password": PASSWORD,
            "code": fake.code(OWNER),
            "remember": remember,
        },
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    return window


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    return center_gateway


def _with_a_pin(window: TestClient) -> None:
    answer = window.put(
        "/api/v1/auth/screen/pin", json={"pin": PIN, "password": PASSWORD}, headers=HEADERS
    )
    assert answer.status_code == 200, answer.text


def _wrong_pins(window: TestClient, times: int) -> None:
    assert window.post("/api/v1/auth/screen/lock", headers=HEADERS).status_code == 200
    for _ in range(times):
        answer = window.post("/api/v1/auth/screen/unlock", json={"pin": WRONG}, headers=HEADERS)
        assert answer.status_code == 401, answer.text


def _rows(action: str) -> int:
    with session_scope() as session:
        return int(
            session.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.action == action))
        )


def test_every_wrong_pin_is_written_down(fake) -> None:
    window = _window(fake, remember=False)
    _with_a_pin(window)
    _wrong_pins(window, 3)
    assert _rows("auth.screen_pin_failed") == 3


def test_the_fifth_takes_this_pcs_copy_of_the_key_and_ends_the_session(fake) -> None:
    window = _window(fake, remember=False)
    _with_a_pin(window)
    with session_scope() as session:
        assert installation_vault.ready(session), "or there is nothing to take"

    _wrong_pins(window, 5)

    assert window.get("/api/v1/auth/session").json()["authenticated"] is False
    with session_scope() as session:
        assert not installation_vault.ready(session)
        ended = session.scalars(select(LoginEvent.logout_reason)).all()
    assert "screen_pin_exhausted" in ended
    assert _rows("auth.screen_pin_failed") == 5


def test_the_browser_does_not_give_the_tries_back(fake) -> None:
    """*Sign in with Saba MoBeLa* opens the vault with the PC's own copy of the key. With the
    copy gone it asks for the password first."""
    window = _window(fake, remember=False)
    _with_a_pin(window)
    _wrong_pins(window, 5)

    with session_scope() as session, pytest.raises(auth.HandOffStopped) as refused:
        auth.begin_device_sign_in(
            session, redirect_uri=CALLBACK, keep=False, window_secret="the-windows-own-secret"
        )
    assert refused.value.reason == "password_first"


@pytest.mark.parametrize("another_window", [False, True])
def test_the_kept_sign_in_goes_too(fake, another_window) -> None:
    """It asks for the PIN alone, and counts tries of its own: five more. With another window
    signed in it stayed even where the rest was taken, since only the last session ends it."""
    window = _window(fake, remember=True)
    _with_a_pin(window)
    if another_window:
        _window(fake, remember=False)
    _wrong_pins(window, 5)

    with session_scope() as session:
        assert session.scalar(select(func.count(KeptSignIn.id))) == 0
    answer = window.post("/api/v1/auth/resume", json={"pin": PIN}, headers=HEADERS)
    assert answer.status_code >= 400, "the PIN alone opened it again"


def test_a_wrong_key_at_the_command_line_is_written_down(fake) -> None:
    """The same rollback, at the other door that counts what it refuses."""
    _window(fake, remember=False)
    _restart()
    with pytest.raises(LockedError), session_scope() as session:
        auth.unlock_with_any(session, "not-the-recovery-key")
    assert _rows("vault.unlock_failed") == 1
