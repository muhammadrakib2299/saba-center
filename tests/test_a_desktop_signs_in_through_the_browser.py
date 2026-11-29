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

from app.server.api.deps import SESSION_COOKIE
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
#: What the window holds from its click to its claim (Ruling 18): the state alone is not enough.
SECRET = "the-windows-own-secret"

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
    return auth.begin_device_sign_in(
        _this_test["db"], redirect_uri=R, keep=keep, window_secret=SECRET
    )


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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("completed", None)
    claim = auth.claim_device_sign_in(started.state, window_secret=SECRET)
    assert claim is not None and claim.token and secret_box.unlocked
    assert auth.claim_device_sign_in(started.state, window_secret=SECRET) is None  # Review Focus 4


def test_keep_me_signed_in_holds_through_the_browser(fake, db):
    signed_in_on_the_form_then_out()
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert auth.claim_device_sign_in(started.state, window_secret=SECRET).kept_token


def test_consent_denied_fails_and_claims_nothing(fake, db):  # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, error="access_denied")
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("failed", "denied")
    assert (
        auth.claim_device_sign_in(started.state, window_secret=SECRET) is None
        and not secret_box.unlocked
    )


def test_a_state_this_pc_did_not_start_writes_nothing(fake, db):  # Review Focus 4
    come_back("x" * 43, code="whatever")
    assert auth.device_sign_in_status("x" * 43, window_secret=SECRET) == ("unknown", None)
    # Nothing written down, and the sign-in server was not asked to spend anything.
    assert db.scalar(select(LoginEvent)) is None and fake.requests == []


def test_a_way_back_is_believed_once(fake, db):  # Review Focus 4
    """The state is spent when the browser first comes back, whatever that comes to: a second
    way back with it — even with a code the website really gave — is not a sign-in."""
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code="a" * 43)  # a code the website never gave
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("failed", "expired")
    come_back(started.state, code=approve(started))
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("failed", "expired")
    assert (
        auth.claim_device_sign_in(started.state, window_secret=SECRET) is None
        and not secret_box.unlocked
    )


def test_a_pending_sign_in_is_gone_after_fifteen_minutes(fake, db, monkeypatch):  # Review Focus 3
    signed_in_on_the_form_then_out()
    started = start()
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("waiting", None)
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("unknown", None)


def test_a_sign_in_nobody_claims_does_not_keep_the_vault_open(fake, db, monkeypatch):
    """The browser came back and the window never took the session — closed, or gone. When the
    sign-in goes, so does its session: it was nobody's, and with nobody else signed in it was
    the only thing holding the vault open. The sign-in kept for it goes too."""
    signed_in_on_the_form_then_out()
    started = start(keep=True)
    come_back(started.state, code=approve(started))
    assert (
        auth.device_sign_in_status(started.state, window_secret=SECRET) == ("completed", None)
        and secret_box.unlocked
    )
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("unknown", None)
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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == (
        "failed",
        "unreachable",
    )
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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("failed", "failed")
    assert auth.claim_device_sign_in(started.state, window_secret=SECRET) is None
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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == (
        "failed",
        "password_first",
    )
    assert not secret_box.unlocked
    assert auth.claim_device_sign_in(started.state, window_secret=SECRET) is None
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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == (
        "failed",
        "password_first",
    )
    assert auth.claim_device_sign_in(started.state, window_secret=SECRET) is None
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
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == (
        "failed",
        "vault_shut",
    )
    assert not secret_box.unlocked
    assert installation_vault.ready(db)  # left as it was, for somebody it does open for


def test_lock_the_vault_drops_the_copy(fake, db):
    signed_in_on_the_form_then_out()
    assert installation_vault.ready(db)
    auth.lock_vault(db, actor="owner")
    assert not installation_vault.ready(db)


# ------------------------------------------------------------------ the route half

CALLBACK = "/api/v1/auth/device/callback"
STATUS = "/api/v1/auth/device/status"
CLAIM = "/api/v1/auth/device/claim"
WINDOWS_COOKIE = "tgsell_device"
WINDOWS_PATH = "/api/v1/auth/device"


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server (as ``tests/test_the_app_on_a_server.py``)."""
    from app.server.config import get_settings
    from app.server.infra import secrets as secrets_mod

    monkeypatch.setenv("TGSELL_PUBLIC_URL", "https://center.example")
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", "172.28.0.10")
    monkeypatch.setenv("TGSELL_PEPPER", "a-secret-made-on-the-server-and-kept-there-0123456789")
    get_settings.cache_clear()
    ensure_schema()
    yield
    secrets_mod._machine_pepper.cache_clear()
    get_settings.cache_clear()


def _started_and_approved(client: TestClient, fake) -> tuple[dict, str]:
    """The window clicks *Sign in with Saba MoBeLa*; the person approves at the website."""
    signed_in_on_the_form_then_out()
    started = client.post("/api/v1/auth/device/start", json={}, headers=csrf).json()
    code = fake.device_code(
        OWNER,
        parse_qs(urlsplit(started["authorize_url"]).query)["code_challenge"][0],
        redirect_uri=R,
        jkt=installation_key.thumbprint(),
    )
    return started, code


def test_start_sends_the_browser_back_to_127_0_0_1_never_localhost(client, fake):
    signed_in_on_the_form_then_out()
    answer = client.post("/api/v1/auth/device/start", json={"keep": False}, headers=csrf).json()
    back = parse_qs(urlsplit(answer["authorize_url"]).query)["redirect_uri"][0]
    assert back == "http://127.0.0.1:8765/api/v1/auth/device/callback"


def test_start_on_a_new_installation_says_why(client, fake):
    r = client.post("/api/v1/auth/device/start", json={}, headers=csrf)
    assert r.status_code == 409 and r.json()["code"] == "auth.browser_sign_in_unavailable"
    assert r.json()["errors"] == [{"reason": "new_installation"}]


def test_start_needs_the_origin_header(client, fake):
    signed_in_on_the_form_then_out()
    assert client.post("/api/v1/auth/device/start", json={}).status_code == 403


def test_the_callback_sets_no_cookie_and_says_to_go_back(client, fake):
    started, code = _started_and_approved(client, fake)
    r = client.get(CALLBACK, params={"state": started["state"], "code": code})
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert r.headers["cache-control"] == "no-store" and "close this tab" in r.text
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "<script" not in r.text and "http" not in r.text


def test_the_callback_that_fails_says_to_try_again(client, fake):
    started, _ = _started_and_approved(client, fake)
    r = client.get(CALLBACK, params={"state": started["state"], "error": "access_denied"})
    assert r.status_code == 200 and "could not sign you in" in r.text
    assert "set-cookie" not in r.headers


def test_the_window_claims_the_session_once(client, fake):
    started, code = _started_and_approved(client, fake)
    client.get(CALLBACK, params={"state": started["state"], "code": code})
    waiting = client.get(STATUS, params={"state": started["state"]}).json()
    assert waiting["status"] == "completed"
    first = client.post(CLAIM, json={"state": started["state"]}, headers=csrf)
    assert first.status_code == 200 and SESSION_COOKIE in first.cookies
    # The owner has a PIN (24680): the session arrives behind the screen curtain, as after a
    # hand-off (`tests/test_one_sign_in_for_both_sites.py`).
    body = first.json()
    assert body["authenticated"] is True and body["screen_locked"] is True
    again = client.post(CLAIM, json={"state": started["state"]}, headers=csrf)
    assert again.status_code == 409 and again.json()["code"] == "auth.browser_sign_in_not_waiting"


def test_status_says_how_a_failed_sign_in_ended(client, fake):
    started, _ = _started_and_approved(client, fake)
    client.get(CALLBACK, params={"state": started["state"], "error": "access_denied"})
    answer = client.get(STATUS, params={"state": started["state"]}).json()
    assert answer == {"status": "failed", "reason": "denied"}


def test_status_and_claim_need_the_windows_cookie(client, fake):
    started, code = _started_and_approved(client, fake)
    state = started["state"]
    window = client.cookies.get(WINDOWS_COOKIE, path=WINDOWS_PATH)
    assert window  # set by start, on the window's own response
    client.get(CALLBACK, params={"state": state, "code": code})
    client.cookies.clear()

    # The state alone — what a process that read the browser's history holds.
    assert client.get(STATUS, params={"state": state}).json() == {
        "status": "unknown",
        "reason": None,
    }
    assert client.post(CLAIM, json={"state": state}, headers=csrf).status_code == 409
    # A wrong cookie is the same as none.
    client.cookies.set(WINDOWS_COOKIE, "not-the-one", path=WINDOWS_PATH)
    assert client.get(STATUS, params={"state": state}).json()["status"] == "unknown"
    wrong = client.post(CLAIM, json={"state": state}, headers=csrf)
    assert wrong.status_code == 409 and SESSION_COOKIE not in wrong.cookies

    # Nothing was consumed by those refusals: the window's own cookie still finds it, and claims once.
    client.cookies.clear()
    client.cookies.set(WINDOWS_COOKIE, window, path=WINDOWS_PATH)
    assert client.get(STATUS, params={"state": state}).json()["status"] == "completed"
    won = client.post(CLAIM, json={"state": state}, headers=csrf)
    assert won.status_code == 200 and won.json()["authenticated"] is True
    assert client.post(CLAIM, json={"state": state}, headers=csrf).status_code == 409


def test_the_windows_cookie_is_its_own_and_goes_with_the_claim(client, fake):
    signed_in_on_the_form_then_out()
    r = client.post("/api/v1/auth/device/start", json={}, headers=csrf)
    header = next(v for k, v in r.headers.multi_items() if k == "set-cookie")
    assert header.startswith(WINDOWS_COOKIE + "=")
    assert "HttpOnly" in header and "SameSite=strict" in header
    assert f"Path={WINDOWS_PATH}" in header and "Secure" not in header
    started = r.json()
    code = fake.device_code(
        OWNER,
        parse_qs(urlsplit(started["authorize_url"]).query)["code_challenge"][0],
        redirect_uri=R,
        jkt=installation_key.thumbprint(),
    )
    client.get(CALLBACK, params={"state": started["state"], "code": code})
    claimed = client.post(CLAIM, json={"state": started["state"]}, headers=csrf)
    gone = [
        v
        for k, v in claimed.headers.multi_items()
        if k == "set-cookie" and v.startswith(WINDOWS_COOKIE + "=")
    ]
    assert gone and "Max-Age=0" in gone[0]


def test_the_session_says_when_browser_sign_in_is_ready(client, fake):
    assert client.get("/api/v1/auth/session").json()["browser_sign_in_ready"] is False
    signed_in_on_the_form_then_out()
    assert client.get("/api/v1/auth/session").json()["browser_sign_in_ready"] is True


def test_a_server_refuses_the_device_routes_as_it_does_a_pcs_other_parts(server):
    server_client = TestClient(
        create_app(), base_url="https://center.example", client=("172.28.0.10", 40000)
    )
    for method, path in (
        ("POST", "/api/v1/auth/device/start"),
        ("GET", CALLBACK),
        ("GET", STATUS),
        ("POST", CLAIM),
    ):
        answer = server_client.request(method, path, headers=csrf)
        assert answer.status_code == 409 and answer.json()["code"] == "server.pc_only", path


def _access_line(path: str) -> str:
    """What uvicorn's access log writes for a request, after the log's own gates."""
    import logging

    from app.server.infra.logging import configure_logging

    configure_logging()
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5", "GET", path, "1.1", 200),
        None,
    )
    for gate in logging.getLogger("uvicorn.access").filters:
        gate.filter(record)
    return record.getMessage()


def test_the_callbacks_query_is_not_logged():
    """uvicorn's access line carries the request line, and the callback's has the state and the
    code (Ruling 18). Its query is blanked before the line is written; others are left alone."""
    line = _access_line(f"{CALLBACK}?state=SSS&code=CCC")
    assert "SSS" not in line and "CCC" not in line and CALLBACK in line
    assert "a=1" in _access_line("/api/v1/other?a=1")


# ------------------------------------------------------- giving up, and its loose ends (D218)


def _owner(db) -> User:
    return db.scalar(select(User).where(User.username == OWNER)) or db.scalar(select(User))


def test_a_sign_in_the_window_gave_up_on_opens_nothing_when_allow_comes_late(fake, db):
    """*Cancel* (or *Use a password instead*, or the window going) used to stop only the window
    asking; a late *Allow* in the browser still opened the vault for a session nobody held."""
    signed_in_on_the_form_then_out()
    started = start()
    code = approve(started)

    assert auth.cancel_device_sign_in(db, started.state, window_secret=SECRET) is True
    come_back(started.state, code=code)

    assert not secret_box.unlocked
    assert auth.signed_in_people() == set()
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("unknown", None)


def test_giving_up_after_allow_signs_out_as_a_sign_out_does(fake, db):
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    assert secret_box.unlocked

    auth.cancel_device_sign_in(db, started.state, window_secret=SECRET)

    assert auth.signed_in_people() == set() and not secret_box.unlocked
    db.expire_all()
    assert _owner(db).center_refresh_enc is None, "the sealed refresh token is forgotten"
    assert all(s.status == "revoked" for s in fake.sessions.values() if s.jkt is not None)


def test_another_window_cannot_give_up_on_this_ones_sign_in(fake, db):
    signed_in_on_the_form_then_out()
    started = start()

    assert auth.cancel_device_sign_in(db, started.state, window_secret="another") is False
    assert auth.device_sign_in_status(started.state, window_secret=SECRET)[0] == "waiting"


def test_a_sign_in_nobody_claimed_ends_at_the_sign_in_server_too(fake, db, monkeypatch):
    """The fifteen-minute sweep used to drop only the token here: the website's session and the
    sealed refresh token stayed behind. They go as a sign-out's would."""
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    later = utcnow() + timedelta(minutes=15, seconds=1)
    monkeypatch.setattr(auth, "utcnow", lambda: later)
    assert auth.device_sign_in_status(started.state, window_secret=SECRET) == ("unknown", None)

    auth.flush_closures(db)

    db.expire_all()
    assert _owner(db).center_refresh_enc is None
    assert all(s.status == "revoked" for s in fake.sessions.values() if s.jkt is not None)


def test_five_wrong_pins_drop_this_pcs_copy_of_the_key(fake, db):
    """Five wrong tries end the session -- and since D218 the installation's copy too, so the
    next sign-in through the browser asks for the password first instead of five more tries."""
    signed_in_on_the_form_then_out()
    started = start()
    come_back(started.state, code=approve(started))
    claim = auth.claim_device_sign_in(started.state, window_secret=SECRET)
    assert claim is not None
    entry = auth._tokens[claim.token]
    entry.locked_at = utcnow()
    assert _owner(db).screen_pin_hash, "the form sign-in chose a PIN"

    for _ in range(auth.MAX_FAILED_PIN):
        with pytest.raises(auth.AuthError):
            auth.unlock_screen(db, claim.token, pin="0000", password="")

    assert installation_vault.ready(db) is False
    with pytest.raises(auth.HandOffStopped) as stopped:
        start()
    assert "password_first" in (str(stopped.value), getattr(stopped.value, "reason", None))
