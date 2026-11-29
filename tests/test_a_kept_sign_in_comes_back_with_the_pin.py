"""A kept sign-in comes back with the PIN (**D208**).

The owner, 2026-11-22: *"if user login successfully then if the app user close then reopen the
app then need again login, with all details … need save cookies or sessions so that user will
don't need login lots of time."* A session lives in memory and the vault shuts with the last
one, so every opening of the app asked for the email, the password and the code again.

*Keep me signed in* leaves a cookie in the app's window and a row here. The same person comes
back with their PIN — once the sign-in server has been asked again — until the row runs out.
What must not work comes first: each of those is a way into the vault without a password.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.server.infra import center as gateway
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import KeptSignIn, LoginEvent, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, kept_sign_ins
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
PIN = "24680"
KEPT = "tgsell_kept"
SESSION = "tgsell_session"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    return center_gateway


def _restart() -> None:
    """The app closed and opened again: sessions, the vault and held tokens are gone."""
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    # A test that stands in another PC's pepper replaces the cached function with a plain one,
    # and the conftest's monkeypatch puts it back only after this runs.
    getattr(secrets_mod._machine_pepper, "cache_clear", lambda: None)()


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _kept(client: TestClient, fake, *, pin: str | None = PIN) -> TestClient:
    """Signed in with *Keep me signed in* ticked, a PIN chosen, then the app closed."""
    answer = client.post(
        "/api/v1/auth/login",
        json={
            "identifier": OWNER,
            "password": PASSWORD,
            "code": fake.code(OWNER),
            "remember": True,
        },
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    if pin is not None:
        chosen = client.put(
            "/api/v1/auth/screen/pin", json={"pin": pin, "password": PASSWORD}, headers=HEADERS
        )
        assert chosen.status_code == 200, chosen.text
    _close(client)
    return client


def _close(client: TestClient) -> None:
    """The window closes: its session cookie goes with it, the kept one stays."""
    client.cookies.delete(SESSION)
    _restart()


def _resume(client: TestClient, **secret: str):
    return client.post("/api/v1/auth/resume", json=secret, headers=HEADERS)


def _rows() -> list[KeptSignIn]:
    with session_scope() as session:
        rows = list(session.scalars(select(KeptSignIn)))
        for row in rows:
            session.expunge(row)
        return rows


def _state(client: TestClient) -> dict:
    return client.get("/api/v1/auth/session").json()


# ------------------------------------------------------------------ what is kept, and where


def test_only_a_ticked_sign_in_is_kept(fake) -> None:
    client = _client()

    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )

    assert answer.json()["authenticated"] is True
    assert KEPT not in answer.cookies
    assert _rows() == []


def test_a_kept_sign_in_is_a_cookie_of_its_own_and_a_row_with_no_token(fake) -> None:
    client = _client()
    answer = client.post(
        "/api/v1/auth/login",
        json={
            "identifier": OWNER,
            "password": PASSWORD,
            "code": fake.code(OWNER),
            "remember": True,
        },
        headers=HEADERS,
    )

    cookie = next(line for line in answer.headers.get_list("set-cookie") if line.startswith(KEPT))
    assert "HttpOnly" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert f"Max-Age={30 * 24 * 3600}" in cookie
    token = client.cookies.get(KEPT)
    (row,) = _rows()
    assert row.token_hash != token and len(row.token_hash) == 64
    assert row.expires_at > utcnow() + timedelta(days=29)
    # The token itself is nowhere in the database.
    with session_scope() as session:
        everything = "\n".join(
            str(dict(r._mapping))
            for table in ("kept_sign_ins", "users", "settings", "audit_events", "login_events")
            for r in session.execute(text(f"select * from {table}"))
        )
    assert token not in everything


def test_the_cookie_goes_only_to_the_sign_in_routes(fake) -> None:
    client = _kept(_client(), fake)
    sent: list[str] = []
    client.event_hooks["request"] = [lambda request: sent.append(request.headers.get("cookie", ""))]

    client.get("/api/v1/health")
    client.get("/api/v1/auth/session")

    assert KEPT not in sent[0]
    assert KEPT in sent[1]


# ------------------------------------------------------------------ what must not work


def test_without_the_cookie_there_is_nothing_to_come_back_to(fake) -> None:
    _kept(_client(), fake)
    stranger = _client()

    assert _state(stranger)["kept_sign_in"] is None
    answer = _resume(stranger, pin=PIN)

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.kept_sign_in_ended"
    assert secret_box.unlocked is False


def test_a_cookie_that_is_not_one_of_ours_is_not_looked_up(fake) -> None:
    client = _kept(_client(), fake)
    # In place of ours: the same name, domain and path. Set with no domain, the jar kept both and
    # sent ours first, and the test read a real resume as the refusal it was waiting for.
    client.cookies.set(KEPT, "x" * 43, domain="127.0.0.1", path="/api/v1/auth")
    assert [cookie.value for cookie in client.cookies.jar if cookie.name == KEPT] == ["x" * 43]

    assert _resume(client, pin=PIN).json()["code"] == "auth.kept_sign_in_ended"


def test_a_wrong_pin_opens_nothing_and_says_how_many_tries_are_left(fake) -> None:
    client = _kept(_client(), fake)

    answer = _resume(client, pin="13579")

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.invalid_credentials"
    assert "4 tries left" in answer.json()["detail"]
    assert secret_box.unlocked is False
    assert _state(client)["authenticated"] is False
    (row,) = _rows()
    assert row.failed_attempts == 1
    with session_scope() as session:
        assert list(session.scalars(select(LoginEvent.reason))) == [None, "bad_pin"]


def test_five_wrong_pins_end_the_kept_sign_in_for_good(fake) -> None:
    client = _kept(_client(), fake)
    for _ in range(4):
        assert _resume(client, pin="13579").status_code == 401

    fifth = _resume(client, pin="13579")
    right = _resume(client, pin=PIN)

    assert fifth.json()["code"] == "auth.kept_sign_in_ended"
    assert right.json()["code"] == "auth.kept_sign_in_ended"
    assert _rows() == []
    assert _state(client)["kept_sign_in"] is None


def test_the_tries_survive_a_restart(fake) -> None:
    """Counted on the row: closing the app between guesses hands out no more of them."""
    client = _kept(_client(), fake)
    for _ in range(3):
        _resume(client, pin="13579")
    _restart()

    answer = _resume(client, pin="13579")

    assert "1 try left" in answer.json()["detail"]


def test_a_wrong_pin_does_not_lock_the_account(fake) -> None:
    """The tries are the row's: a passer-by's guesses must not lock the owner out of the form."""
    client = _kept(_client(), fake)
    for _ in range(5):
        _resume(client, pin="13579")

    fresh = _client().post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )

    assert fresh.json()["authenticated"] is True


def test_a_kept_sign_in_past_its_day_is_gone(fake) -> None:
    client = _kept(_client(), fake)
    with session_scope() as session:
        session.execute(
            text("update kept_sign_ins set expires_at = :then"),
            {"then": (utcnow() - timedelta(minutes=1)).isoformat()},
        )

    assert _state(client)["kept_sign_in"] is None
    assert _resume(client, pin=PIN).json()["code"] == "auth.kept_sign_in_ended"


def test_the_copy_does_not_open_on_another_pc(fake, monkeypatch) -> None:
    """The data folder and the cookie, carried to a machine whose pepper is another."""
    client = _kept(_client(), fake)
    monkeypatch.setattr(secrets_mod, "_machine_pepper", lambda: b"another-pc-pepper")

    answer = _resume(client, pin=PIN)

    assert answer.json()["code"] == "auth.kept_sign_in_ended"
    assert secret_box.unlocked is False
    assert _rows() == []


def test_the_data_folder_alone_opens_nothing(fake) -> None:
    _kept(_client(), fake)
    (row,) = _rows()

    assert secrets_mod.open_for_a_kept_sign_in(row.key_copy, "y" * 43) is None


def test_the_sign_in_server_is_asked_before_anybody_is_let_in(fake) -> None:
    client = _kept(_client(), fake)
    fake.members[OWNER].switched_on = False

    answer = _resume(client, pin=PIN)

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.kept_sign_in_ended"
    assert "no longer allows" in answer.json()["detail"]
    assert _rows() == []
    assert secret_box.unlocked is False  # opened to ask, and shut again: nobody came in


def test_without_the_sign_in_server_the_seven_days_still_end(fake) -> None:
    client = _kept(_client(), fake)
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == OWNER))
        user.center_contact_at = utcnow() - timedelta(days=gateway.OFFLINE_DAYS, minutes=1)
    fake.reachable = False

    answer = _resume(client, pin=PIN)

    assert answer.status_code == 503
    assert "more than 7 days" in answer.json()["detail"]
    assert _rows() == []
    assert secret_box.unlocked is False


def test_a_person_switched_off_here_is_not_brought_back(fake) -> None:
    client = _kept(_client(), fake)
    with session_scope() as session:
        session.execute(text("update users set active = 0"))

    assert _state(client)["kept_sign_in"] is None
    assert _resume(client, pin=PIN).json()["code"] == "auth.kept_sign_in_ended"
    assert _rows() == []


# ------------------------------------------------------------------ coming back


def test_the_signed_out_window_is_told_whose_sign_in_it_keeps(fake) -> None:
    client = _kept(_client(), fake)

    state = _state(client)

    assert state["authenticated"] is False
    assert state["kept_sign_in"]["name"] == "Pat Owner"
    assert state["kept_sign_in"]["email"] == OWNER
    assert state["kept_sign_in"]["pin_set"] is True
    assert state["kept_sign_in"]["until"]


def test_the_pin_brings_the_same_person_back_with_the_vault_open(fake) -> None:
    client = _kept(_client(), fake)
    asked = len(fake.requests)

    answer = _resume(client, pin=PIN)

    assert answer.status_code == 200, answer.text
    state = answer.json()
    assert state["authenticated"] is True
    assert state["user"]["email"] == OWNER
    # Not behind the curtain a sign-in ends on: the PIN was given a moment ago.
    assert state["screen_locked"] is False
    assert state["signed_in_offline"] is False
    assert secret_box.unlocked is True
    # The sign-in server was asked again, with the refresh token sealed in the vault.
    paths = [path for method, path, body in fake.requests[asked:]]
    assert paths[:2] == ["/token/refresh", "/me"]
    # And the app works: a route behind the sign-in answers.
    assert client.get("/api/v1/me").status_code == 200


def test_the_password_is_the_way_back_for_a_forgotten_pin(fake) -> None:
    client = _kept(_client(), fake)

    assert _resume(client, password=PASSWORD).json()["authenticated"] is True


def test_somebody_with_no_pin_comes_back_with_the_password(fake) -> None:
    client = _kept(_client(), fake, pin=None)

    assert _state(client)["kept_sign_in"]["pin_set"] is False
    assert _resume(client, pin=PIN).status_code == 401
    assert _resume(client, password=PASSWORD).json()["authenticated"] is True


def test_coming_back_does_not_start_the_period_again(fake) -> None:
    client = _kept(_client(), fake)
    (before,) = _rows()

    _resume(client, pin=PIN)

    (after,) = _rows()
    assert after.expires_at == before.expires_at
    assert after.last_used_at is not None
    assert after.failed_attempts == 0


def test_without_the_sign_in_server_a_kept_sign_in_comes_back_offline_this_week(fake) -> None:
    client = _kept(_client(), fake)
    fake.reachable = False

    answer = _resume(client, pin=PIN)

    assert answer.json()["authenticated"] is True
    assert answer.json()["signed_in_offline"] is True


def test_it_comes_back_to_an_app_that_never_closed(fake) -> None:
    """start.bat's window closed, the server ran on: the vault is still open for somebody
    else. The copy must open to that very key, and the PIN is still asked."""
    client = _kept(_client(), fake)
    other = _client()
    other.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )
    assert secret_box.unlocked is True

    assert _resume(client, pin="13579").status_code == 401
    assert _resume(client, pin=PIN).json()["authenticated"] is True


# ------------------------------------------------------------------ what ends it


def test_signing_out_ends_the_kept_sign_in(fake) -> None:
    client = _kept(_client(), fake)
    _resume(client, pin=PIN)

    out = client.post("/api/v1/auth/logout", headers=HEADERS)

    assert out.json()["kept_sign_in"] is None
    assert _rows() == []
    assert client.cookies.get(KEPT) is None
    assert _state(client)["kept_sign_in"] is None


def test_use_another_account_ends_it_without_a_session(fake) -> None:
    client = _kept(_client(), fake)

    out = client.post("/api/v1/auth/logout", headers=HEADERS)

    assert out.status_code == 200
    assert out.json()["kept_sign_in"] is None
    assert _rows() == []


def test_signing_in_on_the_form_again_replaces_what_this_window_kept(fake) -> None:
    client = _kept(_client(), fake)

    client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )

    assert _rows() == []
    assert client.cookies.get(KEPT) is None


def test_locking_the_vault_ends_every_kept_sign_in(fake) -> None:
    client = _kept(_client(), fake)
    _resume(client, pin=PIN)

    client.post("/api/v1/auth/lock", headers=HEADERS)

    assert _rows() == []


def test_signing_out_everywhere_else_ends_the_other_windows_kept_sign_ins(fake) -> None:
    here = _kept(_client(), fake)
    elsewhere = _client()
    elsewhere.post(
        "/api/v1/auth/login",
        json={
            "identifier": OWNER,
            "password": PASSWORD,
            "code": fake.code(OWNER),
            "remember": True,
        },
        headers=HEADERS,
    )
    assert len(_rows()) == 2
    _resume(here, pin=PIN)

    here.post("/api/v1/auth/sessions/revoke-others", headers=HEADERS)

    (left,) = _rows()
    assert left.token_hash == kept_sign_ins._hash(here.cookies.get(KEPT))


# ------------------------------------------------------------------ when nothing is kept


def test_a_sign_in_made_without_the_sign_in_server_is_never_kept(fake) -> None:
    """It gave no code, and a kept sign-in stands for the password and the code."""
    client = _client()
    client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )
    _close(client)
    fake.reachable = False

    offline = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "remember": True},
        headers=HEADERS,
    )

    assert offline.json()["signed_in_offline"] is True
    assert _rows() == []
    assert client.cookies.get(KEPT) is None


def test_a_sign_in_that_stops_at_the_vault_step_is_kept_once_the_vault_opens(fake) -> None:
    from app.server.domain.states import UserRole
    from app.server.services import users

    ensure_schema()
    with session_scope() as session:
        recovery_key = auth.create_vault(session)
        users.create_user(
            session,
            username="rakib",
            email=OWNER,
            password="An-old-local-passw0rd",
            role=UserRole.OWNER,
            phone_required=False,
        )
    _restart()
    client = _client()
    first = client.post(
        "/api/v1/auth/login",
        json={
            "identifier": OWNER,
            "password": PASSWORD,
            "code": fake.code(OWNER),
            "remember": True,
        },
        headers=HEADERS,
    )
    assert first.json()["vault_required"] is True
    assert _rows() == []

    opened = client.post("/api/v1/auth/vault", json={"passphrase": recovery_key}, headers=HEADERS)

    assert opened.json()["authenticated"] is True
    assert len(_rows()) == 1
    assert client.cookies.get(KEPT)
