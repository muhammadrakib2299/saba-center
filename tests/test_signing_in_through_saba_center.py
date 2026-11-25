"""Signing in through Saba Center (**D115**).

The operator, 2026-11-12: *"center.sabamobela.com — only those users have account this site,
using the same credentials user will be login our software."* So a person signs in here with
their Saba MoBeLa team account: the email, the password and the authenticator code are checked
by the gateway, and its project switch *Saba Center* says whether they may use this app at all.
This PC keeps only what a sign-in leaves behind — who they are here, their copy of the vault's
key, the gateway's refresh token sealed in the vault — and the right to let them in without the
gateway for seven days after it last answered for them.

The refusals come first: every one of them is a way in if it is wrong. These tests sign in
through ``tests/fake_center.py``, which answers as the website's gateway does.
"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.server.config import get_settings
from app.server.infra import center as gateway
from app.server.infra.db import get_session_factory, session_scope, utcnow
from app.server.infra.models import AuditEvent, LoginEvent, SettingRow, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
OPERATOR = "Operator.One@Example.test"
PASSWORD = "the-owner-passw0rd"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    """Lockouts, sessions and held tokens live in memory: each test starts a new process."""
    _restart()
    yield
    _restart()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(OPERATOR, "the-operator-passw0rd")
    return center_gateway


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _sign_in(client: TestClient, email: str, password: str, code: str | None) -> httpx.Response:
    body = {"identifier": email, "password": password}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _row(email: str) -> User | None:
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == email.lower()))
        if user is not None:
            session.expunge(user)
        return user


def _failures(email: str) -> list[str]:
    with session_scope() as session:
        rows = session.scalars(
            select(LoginEvent.reason).where(LoginEvent.identifier == email)
        ).all()
        return [r for r in rows if r]


def _signed_in_once(fake, client: TestClient | None = None) -> TestClient:
    client = client or _client()
    answer = _sign_in(client, OWNER, PASSWORD, fake.code(OWNER))
    assert answer.status_code == 200, answer.text
    return client


def _notes(*actions: str) -> list[str]:
    """What the activity log says for these actions, as a person reads it."""
    with session_scope() as session:
        rows = session.scalars(select(AuditEvent.note).where(AuditEvent.action.in_(actions))).all()
        return [note for note in rows if note]


def _names_the_sign_in_server(words: str) -> None:
    """**D116**: the app is *Saba Center*. Words that call the gateway by that name read as the
    app talking about itself — *Saba Center cannot be reached*, on a screen titled Saba Center —
    so in everything a person reads the gateway is *the sign-in server*."""
    assert "sign-in server" in words, words
    assert "Saba Center" not in words, words


# ------------------------------------------------------------------ what must not work


def test_a_wrong_password_is_refused_and_counted(fake) -> None:
    answer = _sign_in(_client(), OWNER, "not-the-password", fake.code(OWNER))

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.invalid_credentials"
    assert "do not match" in answer.json()["detail"]
    assert _failures(OWNER) == ["bad_password"]
    assert _row(OWNER) is None  # nobody is made for a refused sign-in
    assert secret_box.unlocked is False


def test_five_wrong_passwords_lock_the_name_here_before_the_gateway_is_asked(fake) -> None:
    client = _client()
    for _ in range(5):
        _sign_in(client, OWNER, "not-the-password", fake.code(OWNER))
    asked = len(fake.requests)

    locked = _sign_in(client, OWNER, PASSWORD, fake.code(OWNER))

    assert locked.status_code == 429
    assert len(fake.requests) == asked  # refused here; Saba Center was not asked


def test_a_wrong_code_is_refused_by_name(fake) -> None:
    answer = _sign_in(_client(), OWNER, PASSWORD, "000000")

    assert answer.status_code == 401
    assert answer.json()["code"] == "auth.code_invalid"
    assert _failures(OWNER) == ["bad_code"]


def test_a_code_works_once(fake) -> None:
    code = fake.code(OWNER)
    assert _sign_in(_client(), OWNER, PASSWORD, code).status_code == 200

    again = _sign_in(_client(), OWNER, PASSWORD, code)

    assert again.json()["code"] == "auth.code_invalid"


def test_no_code_at_all_signs_nobody_in(fake) -> None:
    # Before D207 a sign-in with no code was a wrong code. Since D207 it is the first half: the
    # password is checked and the code is asked for next. What has not changed is the point of
    # this test — nobody is signed in without the code.
    client = _client()
    answer = _sign_in(client, OWNER, PASSWORD, None)

    assert answer.status_code == 200
    assert answer.json()["code_required"] is True
    assert answer.json()["authenticated"] is False
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"suspended": True}, "suspended"),
        ({"enrolled": False}, "no authenticator"),
    ],
)
def test_the_gateways_refusal_is_shown_in_its_own_words(fake, change, words) -> None:
    # A switch that is off is a refusal of its own, in the app's words (SI2, SI8):
    # `test_a_refusal_after_the_code_is_said_as_what_it_is.py`.
    for key, value in change.items():
        setattr(fake.members[OWNER], key, value)

    answer = _sign_in(_client(), OWNER, PASSWORD, fake.code(OWNER))

    assert answer.status_code == 403
    assert answer.json()["code"] == "auth.center_refused"
    assert words in answer.json()["detail"]
    assert _row(OWNER) is None
    # Not a guess: a refusal like this does not count toward the lockout.
    with session_scope() as session:
        assert session.scalar(text("select count(*) from users")) == 0


def test_the_gateways_throttle_is_passed_on(fake) -> None:
    fake.throttled = True

    answer = _sign_in(_client(), OWNER, PASSWORD, fake.code(OWNER))

    assert answer.status_code == 429
    assert "sign-in server" in answer.json()["detail"]


def test_an_address_that_is_not_an_email_is_refused_before_the_gateway(fake) -> None:
    answer = _sign_in(_client(), "owner", PASSWORD, fake.code(OWNER))

    assert answer.status_code == 401
    assert "email address" in answer.json()["detail"]
    assert fake.requests == []


def test_a_person_switched_off_on_this_pc_is_refused_even_when_the_gateway_says_yes(
    fake,
) -> None:
    _signed_in_once(fake)
    _restart()
    with session_scope() as session:
        session.execute(text("update users set active = 0"))

    answer = _sign_in(_client(), OWNER, PASSWORD, fake.code(OWNER))

    assert answer.status_code == 401
    assert "switched off on this PC" in answer.json()["detail"]
    assert secret_box.unlocked is False


# ------------------------------------------------------------------ who they are here


def test_the_first_person_ever_signed_in_owns_this_pc_and_the_next_is_a_member(fake) -> None:
    _signed_in_once(fake)
    second = _sign_in(_client(), OPERATOR, "the-operator-passw0rd", fake.code(OPERATOR))

    assert second.status_code == 200, second.text
    owner, operator = _row(OWNER), _row(OPERATOR)
    assert (owner.role, operator.role) == ("owner", "member")
    assert owner.full_name == "Pat Owner"
    # A username, made from the address, for the pages that show one.
    assert owner.username == "owner"
    assert operator.username == "operator.one"
    assert owner.center_linked_at is not None


def test_the_first_sign_in_makes_the_vault_and_shows_its_recovery_key_once(fake) -> None:
    client = _client()

    first = _sign_in(client, OWNER, PASSWORD, fake.code(OWNER)).json()

    assert first["authenticated"] is True
    assert first["recovery_key"]
    assert client.get("/api/v1/auth/session").json().get("recovery_key") is None


def test_a_new_person_is_still_signed_in_when_the_next_request_beats_the_commit(fake) -> None:
    """A sign-in's answer leaves before its transaction is committed: the framework sends the
    response and only then runs the request's commit. The browser asks *who am I?* at once, on
    a connection of its own — and for somebody made in that very sign-in it found no row, took
    them for a deleted person, ended the session and, with the last session, shut the vault.

    The first real sign-in on a new PC did exactly this (2026-11-18): the recovery key was
    shown, and the next screen was the sign-in page again. So a session is handed out only for
    a person the database already holds, whoever asks and however soon.
    """
    ensure_schema()
    request = get_session_factory()()  # the sign-in request's own transaction, still open
    try:
        signed_in = auth.login(request, identifier=OWNER, password=PASSWORD, code=fake.code(OWNER))
        assert signed_in.token is not None

        # The answer has gone out with its cookie; the route has not committed yet. The
        # browser's next request arrives now, and reads on a second connection.
        who = auth.principal_for(signed_in.token)

        assert who is not None, "the person just signed in was taken for a deleted one"
        assert who.role == "owner"
        assert auth.signed_in_people() == {who.user_id}
        assert secret_box.unlocked is True  # the last session did not go, so the key did not
    finally:
        request.rollback()
        request.close()


def test_an_account_from_before_the_gateway_is_found_by_its_address(fake) -> None:
    """A person made here before D115 signs in through Saba Center as themselves: same row,
    same role, the password the gateway accepted kept from now on."""
    from app.server.domain.states import UserRole
    from app.server.services import users

    ensure_schema()
    with session_scope() as session:
        auth.create_vault(session)
        users.create_user(
            session,
            username="rakib",
            email=OWNER,
            password="An-old-local-passw0rd",
            role=UserRole.OWNER,
            phone_required=False,
        )
    _restart()

    answer = _sign_in(_client(), OWNER, PASSWORD, fake.code(OWNER)).json()

    # The copy of the vault key was made under the old local password: one more answer.
    assert answer["vault_required"] is True
    row = _row(OWNER)
    assert (row.username, row.role) == ("rakib", "owner")
    assert row.center_linked_at is not None
    # Both are written down, and neither note calls the gateway by this app's name (D116).
    linked, synced = _notes("user.linked"), _notes("auth.password_synced")
    assert len(linked) == 1 and len(synced) == 1
    _names_the_sign_in_server(linked[0])
    _names_the_sign_in_server(synced[0])


def test_the_password_the_gateway_accepted_is_the_one_kept(fake) -> None:
    _signed_in_once(fake)
    fake.members[OWNER].password = "a-changed-passw0rd"

    assert _sign_in(_client(), OWNER, "a-changed-passw0rd", fake.code(OWNER)).status_code == 200

    from app.server.services import passwords

    assert passwords.verify_password(_row(OWNER).password_hash, "a-changed-passw0rd")
    assert not passwords.verify_password(_row(OWNER).password_hash, PASSWORD)


def test_this_pc_names_itself_the_same_way_every_time(fake) -> None:
    _signed_in_once(fake)
    _signed_in_once(fake)

    devices = [body["device"] for method, path, body in fake.requests if path == "/desktop/sign-in"]
    assert len(devices) == 2
    assert devices[0]["reference"] == devices[1]["reference"]
    assert devices[0]["reference"].startswith("TGS-")
    assert devices[0]["platform"] and devices[0]["architecture"] and devices[0]["version"]


# ------------------------------------------------------------------ what is kept


def test_the_refresh_token_is_kept_sealed_and_the_access_token_not_at_all(fake) -> None:
    _signed_in_once(fake)
    (refresh,) = list(fake.refresh_tokens)
    (access,) = list(fake.access_tokens)

    with session_scope() as session:
        dumped = "\n".join(str(row) for row in session.execute(text("select * from users")))
        settings = "\n".join(str(row.value) for row in session.scalars(select(SettingRow)))
        audits = "\n".join(str(row.after) for row in session.scalars(select(AuditEvent)))
    for secret in (refresh, access, PASSWORD):
        assert secret not in dumped
        assert secret not in settings
        assert secret not in audits
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == OWNER))
        assert center_service.refresh_token(user) == refresh
    assert center_service.access_token(_row(OWNER).id) == access


def test_a_restart_leaves_no_access_token_and_a_shut_vault_no_refresh_token(fake) -> None:
    _signed_in_once(fake)
    _restart()

    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == OWNER))
        assert center_service.access_token(user.id) is None
        assert center_service.refresh_token(user) is None  # sealed; the vault is shut


# ------------------------------------------------------------------ without the gateway


def test_without_the_gateway_a_person_who_signed_in_here_this_week_may_sign_in(fake) -> None:
    _signed_in_once(fake)
    _restart()
    fake.reachable = False

    answer = _sign_in(_client(), OWNER, PASSWORD, None)

    assert answer.status_code == 200, answer.text
    state = answer.json()
    assert state["authenticated"] is True
    assert state["signed_in_offline"] is True
    assert state["offline_until"] is not None
    assert secret_box.unlocked is True


def test_a_gateway_that_answers_with_a_server_error_is_no_gateway_at_all(fake) -> None:
    _signed_in_once(fake)
    _restart()
    fake.failing = True

    answer = _sign_in(_client(), OWNER, PASSWORD, None)

    assert answer.status_code == 200, answer.text
    assert answer.json()["signed_in_offline"] is True


def test_without_the_gateway_nobody_new_may_sign_in(fake) -> None:
    fake.reachable = False

    answer = _sign_in(_client(), OWNER, PASSWORD, None)

    assert answer.status_code == 503
    assert answer.json()["code"] == "auth.center_unreachable"
    assert "has not signed in on this PC before" in answer.json()["detail"]
    _names_the_sign_in_server(answer.json()["detail"])
    assert _row(OWNER) is None


def test_without_the_gateway_an_account_from_before_it_may_not_sign_in(fake) -> None:
    """A row made here before D115 has never been answered for by Saba Center."""
    from app.server.domain.states import UserRole
    from app.server.services import users

    ensure_schema()
    with session_scope() as session:
        auth.create_vault(session)
        users.create_user(
            session,
            username="rakib",
            email=OWNER,
            password="An-old-local-passw0rd",
            role=UserRole.OWNER,
            phone_required=False,
        )
    _restart()
    fake.reachable = False

    answer = _sign_in(_client(), OWNER, "An-old-local-passw0rd", None)

    assert answer.status_code == 503


def test_without_the_gateway_the_seven_days_end(fake) -> None:
    _signed_in_once(fake)
    _restart()
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == OWNER))
        user.center_contact_at = utcnow() - timedelta(days=gateway.OFFLINE_DAYS, minutes=1)
    fake.reachable = False

    answer = _sign_in(_client(), OWNER, PASSWORD, None)

    assert answer.status_code == 503
    assert "more than 7 days" in answer.json()["detail"]
    _names_the_sign_in_server(answer.json()["detail"])
    assert secret_box.unlocked is False


def test_without_the_gateway_a_wrong_password_is_still_wrong(fake) -> None:
    _signed_in_once(fake)
    _restart()
    fake.reachable = False

    answer = _sign_in(_client(), OWNER, "not-the-password", None)

    assert answer.status_code == 401
    assert "bad_password" in _failures(OWNER)
    assert secret_box.unlocked is False


def test_a_sign_in_through_the_gateway_is_not_offline(fake) -> None:
    client = _client()
    state = _sign_in(client, OWNER, PASSWORD, fake.code(OWNER)).json()

    assert state["signed_in_offline"] is False
    assert state["offline_until"] is None


# ------------------------------------------------------------------ the address


@pytest.mark.parametrize(
    "url",
    [
        "http://center.sabamobela.com",  # a password in the clear
        "ftp://center.sabamobela.com",
        "https://user:pass@center.sabamobela.com",
        "",
    ],
)
def test_an_address_that_may_not_be_given_a_password_is_refused(monkeypatch, url) -> None:
    monkeypatch.setenv("TGSELL_CENTER_URL", url)
    get_settings.cache_clear()

    with pytest.raises(gateway.CenterUnreachable):
        gateway.base_url()


@pytest.mark.parametrize(
    "url", ["https://center.sabamobela.com", "http://127.0.0.1:8000", "http://localhost:8000"]
)
def test_https_or_this_pc_itself_is_accepted(monkeypatch, url) -> None:
    monkeypatch.setenv("TGSELL_CENTER_URL", url)
    get_settings.cache_clear()

    assert gateway.base_url() == f"{url}/api/v1/center"


def test_the_request_ignores_a_proxy_and_follows_no_redirect(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:3128")
    get_settings.cache_clear()

    client = gateway._client()

    assert client.trust_env is False
    assert client.follow_redirects is False


def test_a_redirect_is_not_followed_with_a_password_in_it(center_gateway) -> None:
    gateway.use_transport_for_tests(
        httpx.MockTransport(
            lambda request: httpx.Response(307, headers={"Location": "https://elsewhere.test/"})
        )
    )

    with pytest.raises(gateway.CenterUnreachable):
        gateway.sign_in(
            email=OWNER,
            password=PASSWORD,
            code="123456",
            device=gateway.Device("TGS-ABCDEF123456", None, "windows", "amd64"),
        )
