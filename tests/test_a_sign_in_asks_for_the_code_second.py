"""A sign-in asks for the code second (**D207**).

The owner, 2026-11-22: *"user first provider their email and password first, if email and password
verified then show the 2FA filed."* The form used to ask for the email, the password and the
authenticator code at once, and a refusal arrived only after all three had been typed — a wrong
password was found out with a code already spent on it.

Now ``/auth/login`` with no code is the first half: the sign-in server checks the password and
says the code is what is next. Nobody is signed in by that answer, nothing is written down for
it, and nothing waits here between the two requests: the second carries the email, the password
and the code, and is checked whole, exactly as a sign-in always was.

The refusals come first. ``tests/fake_center.py`` answers as the website's gateway does — and,
with ``before_two_steps``, as it did before it knew a sign-in could come in two halves.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, LoginEvent, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"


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
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _sign_in(
    client: TestClient, password: str = PASSWORD, code: str | None = None, **more: object
) -> httpx.Response:
    body: dict[str, object] = {"identifier": OWNER, "password": password, **more}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def _attempts() -> list[str | None]:
    with session_scope() as session:
        return list(session.scalars(select(LoginEvent.reason)))


def _people() -> int:
    with session_scope() as session:
        return session.scalar(text("select count(*) from users")) or 0


# ------------------------------------------------------------------ the first half


def test_a_right_password_alone_is_asked_for_the_code_and_signs_nobody_in(fake) -> None:
    client = _client()

    first = _sign_in(client)

    assert first.status_code == 200, first.text
    state = first.json()
    assert state["code_required"] is True
    assert state["password_checked"] is True
    assert state["authenticated"] is False
    # A step, not a sign-in: no session, no cookie, nobody made, nothing opened.
    assert "set-cookie" not in first.headers
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert _people() == 0
    assert secret_box.unlocked is False


def test_the_first_half_sends_the_gateway_no_code_at_all(fake) -> None:
    """An empty string in its place would be refused by the gateway's own validation before
    the password was looked at: the field is left out."""
    _sign_in(_client())

    (asked,) = [body for method, path, body in fake.requests if path == "/desktop/sign-in"]
    assert "code" not in asked
    assert asked["email"] == OWNER


def test_the_first_half_is_not_written_down_and_counts_for_nothing(fake) -> None:
    client = _client()
    for _ in range(8):  # more than the lockout allows wrong ones
        assert _sign_in(client).json()["code_required"] is True

    assert _attempts() == []
    with session_scope() as session:
        assert (
            session.scalars(select(AuditEvent).where(AuditEvent.action.like("auth.%"))).all() == []
        )
    # And the name is not locked by it: the second half still goes through.
    assert _sign_in(client, code=fake.code(OWNER)).json()["authenticated"] is True


def test_a_wrong_password_is_refused_before_anybody_is_asked_for_a_code(fake) -> None:
    answer = _sign_in(_client(), password="not-the-password")

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.invalid_credentials"
    assert _attempts() == ["bad_password"]


def test_five_wrong_passwords_at_the_first_half_lock_the_name(fake) -> None:
    client = _client()
    for _ in range(5):
        _sign_in(client, password="not-the-password")
    asked = len(fake.requests)

    locked = _sign_in(client)

    assert locked.status_code == 429
    assert len(fake.requests) == asked  # refused here; the sign-in server was not asked


@pytest.mark.parametrize(
    ("change", "words"),
    [({"suspended": True}, "suspended"), ({"enrolled": False}, "no authenticator")],
)
def test_what_the_gateway_refuses_after_the_password_is_said_at_the_first_half(
    fake, change, words
) -> None:
    """Somebody with no authenticator is not shown a field for a code they cannot have."""
    for key, value in change.items():
        setattr(fake.members[OWNER], key, value)

    answer = _sign_in(_client())

    assert answer.status_code == 403
    assert answer.json()["code"] == "auth.center_refused"
    assert words in answer.json()["detail"]


def test_whether_the_app_is_switched_on_is_told_to_nobody_who_has_not_given_the_code(fake) -> None:
    fake.members[OWNER].switched_on = False
    client = _client()

    first = _sign_in(client)
    second = _sign_in(client, code=fake.code(OWNER))

    assert first.json()["code_required"] is True  # the same answer as for anybody else
    assert second.status_code == 403
    assert "may not sign in to Saba Center" in second.json()["detail"]


# ------------------------------------------------------------------ the second half


def test_the_second_half_is_a_whole_sign_in(fake) -> None:
    client = _client()
    assert _sign_in(client).json()["code_required"] is True

    second = _sign_in(client, code=fake.code(OWNER))

    assert second.status_code == 200, second.text
    state = second.json()
    assert state["authenticated"] is True
    assert state["code_required"] is False
    assert state["user"]["email"] == OWNER
    assert secret_box.unlocked is True
    # Checked whole by the gateway: the password went with the code.
    sent = [body for method, path, body in fake.requests if path == "/desktop/sign-in"]
    assert [("code" in body, body["password"]) for body in sent] == [
        (False, PASSWORD),
        (True, PASSWORD),
    ]


def test_a_wrong_code_is_refused_by_name_and_the_password_is_not_asked_again(fake) -> None:
    client = _client()
    _sign_in(client)

    wrong = _sign_in(client, code="000000")
    right = _sign_in(client, code=fake.code(OWNER))

    assert wrong.status_code == 401
    assert wrong.json()["code"] == "auth.code_invalid"
    assert right.json()["authenticated"] is True


def test_nothing_waits_here_between_the_two_halves(fake) -> None:
    """The first answer leaves no pending sign-in behind: there is nothing to steal, replay or
    expire, and a restart between the two changes nothing."""
    client = _client()
    first = _sign_in(client)
    assert first.json()["twofa_pending_id"] is None
    assert first.json()["vault_pending_id"] is None
    _restart()

    assert _sign_in(client, code=fake.code(OWNER)).json()["authenticated"] is True


def test_a_password_changed_between_the_halves_is_refused_at_the_second(fake) -> None:
    client = _client()
    _sign_in(client)
    fake.members[OWNER].password = "a-changed-passw0rd"

    second = _sign_in(client, code=fake.code(OWNER))

    assert second.status_code == 401
    assert second.json()["code"] == "auth.invalid_credentials"


# ------------------------------------------------------------------ a gateway from before


def test_an_older_gateway_is_still_asked_for_the_code_second(fake) -> None:
    """A PC updated before the website: its gateway refuses a sign-in with no code unread. The
    form asks for the code all the same — and does not say the password was right, because
    nothing has said so."""
    fake.before_two_steps = True
    client = _client()

    first = _sign_in(client)

    assert first.status_code == 200, first.text
    assert first.json()["code_required"] is True
    assert first.json()["password_checked"] is False
    assert _attempts() == []  # not a wrong code: no code was given

    assert _sign_in(client, code=fake.code(OWNER)).json()["authenticated"] is True


def test_an_older_gateway_finds_the_wrong_password_with_the_code(fake) -> None:
    fake.before_two_steps = True
    client = _client()
    assert _sign_in(client, password="not-the-password").json()["code_required"] is True

    second = _sign_in(client, password="not-the-password", code=fake.code(OWNER))

    assert second.status_code == 401
    assert second.json()["code"] == "auth.invalid_credentials"
    assert _attempts() == ["bad_password"]


# ------------------------------------------------------------------ without the gateway


def test_without_the_gateway_the_first_half_is_the_whole_sign_in(fake) -> None:
    """The seven offline days ask for no code (D115): a person who signed in here this week
    is signed in by the password alone, and is never shown a field nothing could check."""
    client = _client()
    _sign_in(client, code=fake.code(OWNER))
    _restart()
    fake.reachable = False

    answer = _sign_in(client)

    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    assert answer.json()["code_required"] is False
    assert answer.json()["signed_in_offline"] is True


def test_the_person_made_by_a_sign_in_is_made_by_the_second_half(fake) -> None:
    client = _client()
    _sign_in(client)
    assert _people() == 0

    _sign_in(client, code=fake.code(OWNER))

    with session_scope() as session:
        (person,) = session.scalars(select(User)).all()
        assert person.email == OWNER


# ------------------------------------------------------------------ a forgotten password


@pytest.mark.parametrize(
    ("center_url", "page"),
    [
        ("https://center.sabamobela.com", "https://sabamobela.com/password-reset/request"),
        ("https://center.example.test:8443", "https://example.test:8443/password-reset/request"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000/password-reset/request"),
    ],
)
def test_forgot_password_goes_to_the_websites_own_page(monkeypatch, center_url, page) -> None:
    """The password is the Saba MoBeLa account's and is reset on the website, never here: the
    form links to its page, made of the sign-in server's address (``center.`` + the website)."""
    from app.server.config import get_settings

    monkeypatch.setenv("TGSELL_CENTER_URL", center_url)
    get_settings.cache_clear()

    assert _client().get("/api/v1/auth/session").json()["password_reset_url"] == page


def test_an_address_that_may_not_be_used_offers_no_reset_link(monkeypatch) -> None:
    from app.server.config import get_settings

    monkeypatch.setenv("TGSELL_CENTER_URL", "http://center.sabamobela.com")
    get_settings.cache_clear()

    assert _client().get("/api/v1/auth/session").json()["password_reset_url"] is None
