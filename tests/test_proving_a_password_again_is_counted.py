"""A password asked for again is counted and written down, as a sign-in's is (A10).

The review of the installed app's first run, 2026-11-25 (the vault review's A10). Making a new
recovery key, and choosing or changing the screen PIN, ask a signed-in person for their password
again (D80, D127): a session found unattended must not be able to mint the key to everything.
And at exactly such a session the password could be guessed for as long as anybody liked. It was
checked and that was all: no count, no lockout, no row in the person's sign-in history. One right
guess made a new recovery key, and the owner's stopped opening anything.

Now a wrong one is a ``bad_password`` row and an ``auth.login_failed`` event, counted against
the person's name with the sign-in form's own failures, and the try that reaches the limit
takes the session from whoever is at it: the screen locks on a PC where the person has a PIN,
and anywhere else the session ends.
"""

from __future__ import annotations

import pytest
from fake_center import sign_in_as_the_owner
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server.config import get_settings
from app.server.domain.states import LoginStatus
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, KeptSignIn, LoginEvent, SettingRow
from app.server.infra.secrets import SETTINGS_KEY, secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, installation_vault
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "Passw0rd-Test1"
PIN = "24680"
KEY = "/api/v1/auth/vault/recovery-key"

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
def server(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _restart() -> None:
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


def _the_vaults_row() -> dict:
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        assert row is not None
        return dict(row.value)


def _guess(client: TestClient, password: str = "not-the-password"):
    return client.post(KEY, json={"password": password}, headers=HEADERS)


def _failures() -> list[LoginEvent]:
    with session_scope() as session:
        return list(
            session.scalars(
                select(LoginEvent)
                .where(LoginEvent.status == LoginStatus.FAILED)
                .order_by(LoginEvent.id)
            )
        )


def test_a_wrong_password_is_written_down_and_counted(center_gateway) -> None:
    browser = _browser()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=None)

    wrong = _guess(browser)

    assert (wrong.status_code, wrong.json()["code"]) == (401, "auth.invalid_credentials")
    assert wrong.json()["detail"] == (
        "That password did not match. 4 tries left before this session ends."
    )
    (row,) = _failures()
    assert (row.reason, row.identifier) == ("bad_password", OWNER)
    assert row.user_id is not None
    with session_scope() as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "auth.login_failed")
        ).all()
    assert [event.after["reason"] for event in events] == ["bad_password"]


def test_choosing_a_pin_counts_the_same_way(center_gateway) -> None:
    browser = _browser()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=None)

    wrong = browser.put(
        "/api/v1/auth/screen/pin", json={"pin": PIN, "password": "nope-nope"}, headers=HEADERS
    )

    assert wrong.status_code == 401
    assert [row.reason for row in _failures()] == ["bad_password"]


def test_on_a_pc_the_try_that_reaches_the_limit_locks_the_screen(center_gateway) -> None:
    """The person who has a PIN gets the curtain, as when they step away: their PIN brings them
    back. Whoever does not know it gets five wrong PINs and the session ends."""
    browser = _browser()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=PIN)
    before = _the_vaults_row()

    answers = [_guess(browser) for _ in range(5)]

    assert [a.status_code for a in answers] == [401] * 5
    assert answers[3].json()["detail"] == (
        "That password did not match. 1 try left before this screen locks."
    )
    assert answers[4].json()["detail"] == (
        "Too many wrong passwords. The screen is locked: your PIN opens it."
    )
    assert browser.get("/api/v1/auth/session").json()["screen_locked"] is True
    assert _the_vaults_row() == before
    locked = _guess(browser, PASSWORD)
    assert (locked.status_code, locked.json()["code"]) == (403, "auth.screen_locked")


def test_the_right_password_waits_out_the_lockout_and_so_does_the_form(center_gateway) -> None:
    browser = _browser()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=PIN)
    for _ in range(5):
        _guess(browser)
    unlocked = browser.post("/api/v1/auth/screen/unlock", json={"pin": PIN}, headers=HEADERS)
    assert unlocked.status_code == 200, unlocked.text
    before = _the_vaults_row()

    right = _guess(browser, PASSWORD)
    form = _browser().post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )

    assert (right.status_code, right.json()["code"]) == (429, "auth.rate_limited")
    assert right.json()["detail"].startswith("Too many wrong passwords. Try again in ")
    assert "recovery_key" not in right.text
    assert _the_vaults_row() == before
    assert (form.status_code, form.json()["code"]) == (429, "auth.rate_limited")


def test_with_no_pin_it_ends_the_session_and_this_pcs_copy_of_the_key(center_gateway) -> None:
    """Nothing to lock the screen with: the session ends, and the copy that lets the browser sign
    in without the password goes with it, so one click on Allow does not buy the tries back."""
    browser = _browser()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=None)
    with session_scope() as session:
        assert installation_vault.ready(session)

    answers = [_guess(browser) for _ in range(5)]

    assert answers[-1].json()["detail"] == "Too many wrong passwords. Sign in again."
    assert browser.get("/api/v1/auth/session").json()["authenticated"] is False
    with session_scope() as session:
        assert not installation_vault.ready(session)
        closed = session.scalars(
            select(LoginEvent).where(LoginEvent.status == LoginStatus.SUCCESS)
        ).one()
        assert closed.logout_reason == "password_tries_exhausted"


def test_on_a_server_the_try_that_reaches_the_limit_ends_the_session(server, center_gateway):
    browser = _through_the_proxy()
    sign_in_as_the_owner(browser, center_gateway, HEADERS, pin=None)

    answers = [_guess(browser) for _ in range(5)]

    assert answers[-1].json()["detail"] == "Too many wrong passwords. Sign in again."
    assert browser.get("/api/v1/auth/session").json()["authenticated"] is False


def test_with_no_pin_the_kept_sign_in_goes_with_the_session(center_gateway) -> None:
    """*Keep me signed in* asks for the password alone, and counts its own tries: it gave five
    more to whoever had just used up the form's, and a right one lifted the lockout. The last
    session took it along; with a second window of the same person open, it stayed."""
    center_gateway.member(OWNER, PASSWORD)
    browser, elsewhere = _browser(), _browser()
    for window, remember in ((browser, True), (elsewhere, False)):
        signed_in = window.post(
            "/api/v1/auth/login",
            json={
                "identifier": OWNER,
                "password": PASSWORD,
                "code": center_gateway.code(OWNER),
                "remember": remember,
            },
            headers=HEADERS,
        )
        assert signed_in.status_code == 200, signed_in.text
    with session_scope() as session:
        assert session.scalar(select(func.count(KeptSignIn.id))) == 1, "nothing was kept"

    for _ in range(12):
        if "Sign in again" in _guess(browser).text:
            break

    with session_scope() as session:
        assert session.scalar(select(func.count(KeptSignIn.id))) == 0
    assert elsewhere.get("/api/v1/auth/session").json()["authenticated"] is True
