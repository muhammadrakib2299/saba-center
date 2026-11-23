"""A desktop signs in through the browser (**D210**, **D185**).

The owner, 2026-11-23: *"after download exe in login page there add a new option, a button
'login with web' … when user click that button I will be redirect the browser and that browser
need login that account … if everything ok then login successful in exe."* The person signs in
at sabamobela.com in their own browser, where the password is only ever typed on the real
address. The website sends a one-time code back to this PC's own ``127.0.0.1``, and the code is
spent once, with a proof of this installation's key. Nothing is typed in the app.

The first sign-in on a PC is still the password (the owner: *"Password once, then browser"*):
it makes the vault, and lays down a copy of its key sealed to this installation. After that a
sign-in through the browser opens a shut vault with that copy — for a person this PC already
knows, whose own password would have opened it, and for nobody else. The browser stands in for
typing the password; it is never a way to a vault that person could not open. Nor does it bring
anybody new in: a person this PC has never seen signs in on the form first, whatever state the
vault is in.

The tests sign in through ``tests/fake_center.py``, which answers as the website's gateway does.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fake_center import sign_in_as_the_owner
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import UserRole
from app.server.infra import installation_key
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import KeptSignIn, LoginEvent, SettingRow, User
from app.server.infra.secrets import SETTINGS_KEY, secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, installation_vault, kept_sign_ins, users
from app.server.services import center as center_service

#: Where the website sends this PC's browser back to: this app's own loopback callback.
R = "http://127.0.0.1:8765/api/v1/auth/device/callback"
OWNER = "owner@example.test"
OTHER = "other@example.test"
csrf = {"X-Requested-With": "tg-sell"}

#: The fixtures this test asked for, where the helpers below find them. The helpers take none
#: of their own, so that each test reads as the sign-in it describes.
_this_test: dict[str, Any] = {}


@pytest.fixture(autouse=True)
def _a_fresh_process():
    """Sessions, the vault and the sign-ins waiting live in memory: each test starts a new
    process."""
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
    _this_test["fake"] = center_gateway
    return center_gateway


@pytest.fixture
def db():
    ensure_schema()
    with session_scope() as session:
        _this_test["db"] = session
        yield session


@pytest.fixture
def client() -> TestClient:
    return _the_client()


def _the_client() -> TestClient:
    """The app's own window, on this PC: made once a test, when the test or a helper first
    needs it."""
    if "client" not in _this_test:
        ensure_schema()
        _this_test["client"] = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    return _this_test["client"]


def signed_in_on_the_form_then_out() -> None:
    """The first sign-in on this PC, on the form, a PIN chosen; then *Sign out*. The last
    session ends, so the vault shuts — and this installation's copy of its key stays."""
    client = _the_client()
    sign_in_as_the_owner(client, _this_test["fake"], csrf)
    signed_out = client.post("/api/v1/auth/logout", headers=csrf)
    assert signed_out.status_code == 200, signed_out.text
    assert not secret_box.unlocked


def start(keep: bool = False) -> auth.DeviceSignInStarted:
    """The window's click: *Sign in with Saba MoBeLa*."""
    return auth.begin_device_sign_in(_this_test["db"], redirect_uri=R, keep=keep)


def approve(started: auth.DeviceSignInStarted, *, email: str = OWNER) -> str:
    """``email`` signs in at the website and allows it: the website's one-time code, bound to
    the challenge, the way back and the key this PC sent."""
    challenge = parse_qs(urlsplit(started.authorize_url).query)["code_challenge"][0]
    return _this_test["fake"].device_code(
        email, challenge, redirect_uri=R, jkt=installation_key.thumbprint()
    )


def come_back(state: str, code: str = "", error: str = "") -> None:
    """The system browser arrives at this PC's callback with what the website gave it."""
    auth.finish_device_sign_in(
        _this_test["db"],
        state=state,
        code=code,
        error=error,
        client_ip="127.0.0.1",
        user_agent="test",
    )


# ------------------------------------------------------------------ the service half


def test_the_first_sign_in_on_a_pc_is_the_password(fake, db):
    with pytest.raises(auth.HandOffStopped) as stopped:
        start()
    assert stopped.value.reason == "new_installation"


def test_the_form_sign_in_lays_the_copy_down(fake, db):
    signed_in_on_the_form_then_out()
    assert installation_vault.ready(db)


def test_a_password_sign_in_never_waits_on_the_copy(fake, db, monkeypatch):
    """The copy is for the next sign-in through the browser. One that cannot be made costs
    that — the password next time — and never this sign-in, whose password was right."""

    def cannot(session):
        raise RuntimeError("no copy today")

    monkeypatch.setattr(installation_vault, "keep", cannot)
    signed_in_on_the_form_then_out()  # the sign-in itself is asserted there
    assert not installation_vault.ready(db)


def test_a_returning_sign_in_through_the_browser_opens_the_vault(fake, db):
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state) == ("completed", None)
    claim = auth.claim_device_sign_in(started.state)
    assert claim is not None and claim.token and secret_box.unlocked
    assert auth.claim_device_sign_in(started.state) is None  # Review Focus 4


def test_keep_me_signed_in_holds_through_the_browser(fake, db):
    signed_in_on_the_form_then_out()
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert auth.claim_device_sign_in(started.state).kept_token


def test_consent_denied_fails_and_claims_nothing(fake, db):  # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, error="access_denied")
    assert auth.device_sign_in_status(started.state) == ("failed", "denied")
    assert auth.claim_device_sign_in(started.state) is None and not secret_box.unlocked


def test_a_state_this_pc_did_not_start_writes_nothing(fake, db):  # Review Focus 4
    come_back("x" * 43, code="whatever")
    assert auth.device_sign_in_status("x" * 43) == ("unknown", None)
    # Nothing written down, and the sign-in server was not asked to spend anything.
    assert db.scalar(select(LoginEvent)) is None and fake.requests == []


def test_a_way_back_is_believed_once(fake, db):  # Review Focus 4
    """The state is spent when the browser first comes back, whatever that comes to: a second
    way back with it — even with a code the website really gave — is not a sign-in."""
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code="a" * 43)  # a code the website never gave
    assert auth.device_sign_in_status(started.state) == ("failed", "expired")
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state) == ("failed", "expired")
    assert auth.claim_device_sign_in(started.state) is None and not secret_box.unlocked


def test_a_pending_sign_in_is_gone_after_fifteen_minutes(fake, db, monkeypatch):  # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    assert auth.device_sign_in_status(started.state) == ("waiting", None)
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state) == ("unknown", None)


def test_a_sign_in_nobody_claims_does_not_keep_the_vault_open(fake, db, monkeypatch):
    """The browser came back and the window never took the session — closed, or gone. When the
    sign-in goes, so does its session: it was nobody's, and with nobody else signed in it was
    the only thing holding the vault open. The sign-in kept for it goes too."""
    signed_in_on_the_form_then_out()
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state) == ("completed", None) and secret_box.unlocked
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state) == ("unknown", None)
    assert auth.signed_in_people() == set() and not secret_box.unlocked
    auth.flush_closures(db)  # what the next request does with a database session to hand
    assert db.scalar(select(KeptSignIn)) is None


def test_a_sign_in_nobody_claims_is_not_kept_going_in_the_background(fake, db, monkeypatch):
    """Nothing need ask about it again: the keepalive's own question — who is signed in here —
    ends it, so its tokens are not refreshed and the vault does not stay open for it."""
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.signed_in_people() == set() and not secret_box.unlocked


def test_the_sign_in_server_unreachable_at_the_exchange_fails_cleanly(fake, db):  # Review Focus 5
    signed_in_on_the_form_then_out()
    started = start()
    code = approve(started)
    fake.reachable = False  # FakeCenter._handle then raises httpx.ConnectError
    come_back(started.state, code=code)
    assert auth.device_sign_in_status(started.state) == ("failed", "unreachable")
    assert not secret_box.unlocked


def test_a_sign_in_that_breaks_halfway_leaves_nothing_open(fake, db, monkeypatch):
    """Never an error in the browser that came back: the window is told it did not finish, and
    nothing of it is left behind — no session nobody will claim, no vault open for nobody."""
    signed_in_on_the_form_then_out()

    def broken(session, user, **_):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(kept_sign_ins, "keep", broken)
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state) == ("failed", "failed")
    assert auth.claim_device_sign_in(started.state) is None
    assert auth.signed_in_people() == set() and not secret_box.unlocked


def test_a_copy_older_than_the_vault_asks_for_the_password_first(fake, db):  # Review Focus 1
    signed_in_on_the_form_then_out()
    assert installation_vault.ready(db)  # current until the vault record changes
    row = db.get(SettingRow, SETTINGS_KEY)
    row.value = {**row.value, "rewrapped": True}  # the vault record changed since the copy
    with pytest.raises(auth.HandOffStopped) as stopped:
        start()
    assert stopped.value.reason == "password_first"


def test_somebody_this_pc_has_never_seen_is_not_let_in_by_the_copy(fake, db):
    """The website vouches for them, and the copy would open the vault: it is not tried. Their
    first sign-in on this PC is the password, so the browser sends them to the form."""
    signed_in_on_the_form_then_out()
    fake.member(OTHER, "another-passw0rd")
    started = start()
    come_back(started.state, code=approve(started, email=OTHER))
    assert auth.device_sign_in_status(started.state) == ("failed", "password_first")
    assert not secret_box.unlocked
    assert auth.claim_device_sign_in(started.state) is None
    assert db.scalar(select(User).where(User.email_key == OTHER)) is None
    # And the session the exchange opened at the sign-in server is not left behind.
    assert fake.live_sessions(OTHER) == []


def test_somebody_new_is_refused_by_the_browser_even_with_the_vault_open(client, fake, db):
    """With somebody signed in, the vault is open — and an open vault on a PC is no sign that a
    password was typed. Somebody new still signs in on the form first, and nobody is made."""
    sign_in_as_the_owner(client, fake, csrf)  # and still signed in
    assert secret_box.unlocked
    fake.member(OTHER, "another-passw0rd")
    started = start()
    come_back(started.state, code=approve(started, email=OTHER))
    assert auth.device_sign_in_status(started.state) == ("failed", "password_first")
    assert auth.claim_device_sign_in(started.state) is None
    assert db.scalar(select(User).where(User.email_key == OTHER)) is None
    assert fake.live_sessions(OTHER) == []


def test_a_person_whose_password_this_pc_does_not_know_cannot_use_the_copy(fake, db):
    """Known here, but never by a password — as a hand-off makes somebody: no copy of the vault's
    key opens with what they type, so the copy does not open it for them either."""
    signed_in_on_the_form_then_out()
    fake.member(OTHER, "another-passw0rd")
    users.create_center_member(
        db, email=OTHER, password=None, full_name=None, role=UserRole.MEMBER, via="handoff"
    )
    started = start()
    come_back(started.state, code=approve(started, email=OTHER))
    assert auth.device_sign_in_status(started.state) == ("failed", "vault_shut")
    assert not secret_box.unlocked
    assert installation_vault.ready(db)  # left as it was, for somebody it does open for


def test_lock_the_vault_drops_the_copy(fake, db):
    signed_in_on_the_form_then_out()
    assert installation_vault.ready(db)
    auth.lock_vault(db, actor="owner")
    assert not installation_vault.ready(db)
