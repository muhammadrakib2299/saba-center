"""Local mode: the app runs on this PC while the sign-in server is closed (**D261**).

The owner, 2026-12-22, on a new PC with the server switched off over a bill: *"we need to start
project and run project locally until we update ... I am planning to purchase new server from
another vps server provider"*. The app has no accounts of its own (D115): the sign-in server
checks every sign-in, and the seven days without it are for somebody who has signed in on that PC
before. So on a new PC with the server closed, nobody could come in at all.

In local mode the app answers its own questions to the sign-in server: on a PC with nobody yet,
the first person becomes its owner with the email and password they choose; after that, whoever is
in this PC's own list signs in with the password it last knew. It is never on by itself where the
sign-in server has vouched for somebody, and never at all in the installed app or on a server.

What must not work comes first: each of those is a way past the sign-in server.
"""

from __future__ import annotations

import sys
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.domain.states import UserRole
from app.server.infra import center as gateway
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AuditEvent, LoginEvent, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, center_keepalive, device_permissions, local_mode, users
from app.server.services import center as center_service
from tests.test_start_bat_loads_the_code_in_its_folder import START_BAT, _code, _section, _text

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "a-passw0rd-of-mine"
PIN = "24680"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


@pytest.fixture
def server(center_gateway):
    """The real sign-in server, closed until a test opens it."""
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.reachable = False
    return center_gateway


def _restart() -> None:
    """The app closed: sessions, the vault, held tokens and local mode are gone with it."""
    local_mode.end()
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _start(mode: str = "when-closed") -> str:
    """``start.bat``, as far as this is concerned: what it says in its window."""
    ensure_schema()
    return "\n".join(local_mode.begin(mode))


def _sign_in(client: TestClient, email=OWNER, password=PASSWORD, code=None, **more):
    body = {"identifier": email, "password": password, **more}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def _state(client: TestClient) -> dict:
    return client.get("/api/v1/auth/session").json()


def _person(email: str = OWNER) -> User | None:
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == email.lower()))
        if user is not None:
            session.expunge(user)
        return user


def _set_up_here(client: TestClient) -> None:
    """This PC's owner made in local mode, then the app closed."""
    _start()
    assert _sign_in(client).status_code == 200
    _close(client)


def _signed_in_through(server, client: TestClient, **more) -> None:
    """A PC whose owner the sign-in server vouched for, then the app closed and so is it."""
    server.reachable = True
    assert _sign_in(client, code=server.code(OWNER), **more).status_code == 200
    _close(client)
    server.reachable = False
    server.requests.clear()


def _close(client: TestClient) -> None:
    client.cookies.delete("tgsell_session")
    _restart()


# ------------------------------------------------------------------- what must not work


def test_it_is_never_on_by_itself_where_the_sign_in_server_vouched_for_somebody(server) -> None:
    client = _client()
    _signed_in_through(server, client)

    said = _start()

    assert local_mode.active() is False
    assert "7 days" in said and "start.bat local" in said
    # The seven days stand as they were: in for now, and out when they are over.
    assert _sign_in(client).json()["authenticated"] is True
    _close(client)
    with session_scope() as session:
        user = session.scalar(select(User))
        user.center_contact_at = utcnow() - timedelta(days=8)
    _start()
    assert _sign_in(client).json()["code"] == "auth.center_unreachable"


def test_asked_for_it_gives_way_to_a_sign_in_server_that_answers(server) -> None:
    """Whom a team manager has switched off on the website is not let in by a word typed here."""
    client = _client()
    _signed_in_through(server, client)
    server.reachable = True

    said = _start("always")

    assert local_mode.active() is False
    assert "answers" in said
    assert _sign_in(client).json()["code_required"] is True


def test_once_the_server_has_vouched_for_them_its_seven_days_are_the_rule(server) -> None:
    """Set up here, then signed in through the server when it was back: from then on a closing is
    the seven days' to bridge. Also from a website that sends no account id to know people by."""
    client = _client()
    _set_up_here(client)
    server.members[OWNER].account_id = ""
    server.reachable = True
    _start()
    assert _sign_in(client, code=server.code(OWNER)).status_code == 200
    assert _person().website_account_id is None
    _close(client)
    server.reachable = False

    _start()

    assert local_mode.active() is False


def test_people_this_pc_had_before_do_not_come_back_through_it(server) -> None:
    """Somebody already on this PC whom the sign-in server never vouched for -- an account from
    before D115, say. A closed server is not their way in."""
    ensure_schema()
    with session_scope() as session:
        users.create_center_member(
            session, email=OWNER, password=PASSWORD, full_name=None, role=UserRole.OWNER
        )

    _start()

    assert local_mode.active() is False
    assert _sign_in(_client()).json()["code"] == "auth.center_unreachable"


def test_a_sign_in_kept_in_local_mode_ends_when_the_server_is_back(server) -> None:
    """The server never gave it, so it brings nobody back past the server -- and it is not shown
    to the server either: a token of this PC's own making is no business of its."""
    client = _client()
    _start()
    assert _sign_in(client, remember=True).status_code == 200
    client.put("/api/v1/auth/screen/pin", json={"pin": PIN, "password": PASSWORD}, headers=HEADERS)
    _close(client)
    server.reachable = True
    _start()
    server.requests.clear()

    back = client.post("/api/v1/auth/resume", json={"pin": PIN}, headers=HEADERS)

    assert (back.status_code, back.json()["code"]) == (401, "auth.kept_sign_in_ended")
    assert server.requests == []
    assert _sign_in(client, code=server.code(OWNER)).json()["authenticated"] is True


_MADE_HERE = "local-1-kept-from-a-day-the-server-was-closed"


@pytest.mark.parametrize(
    "ask",
    [
        lambda token, folder: gateway.me(token),
        lambda token, folder: gateway.refresh(token),
        lambda token, folder: gateway.sign_out(token),
        lambda token, folder: gateway.latest_version(token),
        lambda token, folder: gateway.my_connections(token, "a-public-key", "a-key-id"),
        lambda token, folder: gateway.approve_seller_login(token, "15550100", b"a-qr-token"),
        lambda token, folder: gateway.download_installer(
            token, version="9.9.9", size=1, sha256="0" * 64, target=folder / "setup.exe"
        ),
    ],
    ids=["me", "refresh", "sign-out", "update", "connections", "approve", "installer"],
)
def test_a_token_this_pc_made_is_shown_to_the_server_by_nobody(server, ask, tmp_path) -> None:
    """Not by the five-minute check alone: signing out, the update check and the connections
    from center each carry a member's token, and each of them works from what is kept. With
    local mode over, one of this PC's own making goes nowhere, whoever asks with it."""
    server.reachable = True
    assert not local_mode.active()

    with pytest.raises(gateway.CenterRefusal) as refused:
        ask(_MADE_HERE, tmp_path)

    assert (refused.value.status, refused.value.code) == (401, "LOCAL_MODE_ENDED")
    assert server.requests == []
    assert not list(tmp_path.iterdir())


def test_a_wrong_password_and_a_stranger_get_the_same_words(server) -> None:
    client = _client()
    _set_up_here(client)
    _start()

    wrong = _sign_in(client, password="not-the-passw0rd")
    stranger = _sign_in(client, email="somebody@example.test")

    assert wrong.status_code == stranger.status_code == 401
    assert wrong.json()["detail"] == stranger.json()["detail"]
    assert _person("somebody@example.test") is None, "one owner, and nobody beside them"
    with session_scope() as session:
        reasons = list(session.scalars(select(LoginEvent.reason).where(LoginEvent.reason != "")))
    assert reasons.count("bad_password") == 2, "a guess is a guess, and is counted"


def test_guessing_is_locked_out_here_as_it_is_with_the_server(server) -> None:
    client = _client()
    _set_up_here(client)
    _start()

    for _ in range(5):
        _sign_in(client, password="not-the-passw0rd")

    assert _sign_in(client).status_code == 429


def test_the_first_password_is_one_worth_having(server) -> None:
    """It opens this PC's vault, with no authenticator code beside it."""
    _start()
    client = _client()

    for password, why in (("short1", "at least 10"), ("only-letters-here", "one digit")):
        refused = _sign_in(client, password=password)
        assert refused.status_code == 403
        assert why in refused.json()["detail"]
    assert _person() is None
    assert _state(client)["initialised"] is False


def test_somebody_switched_off_on_this_pc_is_signed_out(server) -> None:
    client = _client()
    _start()
    _sign_in(client)
    with session_scope() as session:
        session.scalar(select(User)).active = False

    with session_scope() as session:
        report = center_keepalive.run(session)

    assert report["signed_out"] == 1
    assert _state(client)["authenticated"] is False


@pytest.mark.parametrize("where", ["a server", "the installed app", "the packed program"])
def test_it_is_start_bats_alone(server, monkeypatch, where) -> None:
    """The installed app is a team member's: the website says whether they may use it, and there
    is no word to type that says otherwise."""
    if where == "a server":
        monkeypatch.setattr(type(get_settings()), "server_mode", property(lambda _: True))
    elif where == "the installed app":
        monkeypatch.setattr(type(get_settings()), "installed_app", property(lambda _: True))
    else:
        monkeypatch.setattr(sys, "frozen", True, raising=False)

    for mode in ("when-closed", "always"):
        _start(mode)
        assert local_mode.active() is False


def test_nothing_else_of_the_website_is_made_up(server) -> None:
    """Its clients, its updates and a member's connections are the website's to give."""
    _start()

    for ask in (
        lambda: gateway.find_clients("a-token", "acme"),
        lambda: gateway.latest_version("a-token"),
        lambda: gateway.my_connections("a-token", "key", "id"),
    ):
        with pytest.raises(gateway.CenterUnreachable):
            ask()


# ---------------------------------------------------------------------- a new PC, no server


def test_a_new_pc_is_set_up_and_used_without_the_sign_in_server(server) -> None:
    said = _start()
    client = _client()
    assert local_mode.active() is True
    assert "local mode" in said and "Saba MoBeLa" in said

    answer = _sign_in(client).json()

    assert answer["authenticated"] is True
    assert answer["recovery_key"], "the vault is made as on any first sign-in"
    person = _person()
    assert person.role is UserRole.OWNER
    assert person.website_account_id is None, "the website has not said who this is"
    assert client.get("/api/v1/accounts", headers=HEADERS).status_code == 200
    with session_scope() as session:
        events = {e.action: e.after for e in session.scalars(select(AuditEvent))}
    assert events["user.created"]["via"] == "local_mode"
    assert events["auth.login"]["via"] == "local_mode", "the record says how they came in"


def test_the_same_person_comes_back_after_a_restart(server) -> None:
    client = _client()
    _set_up_here(client)

    _start()

    assert local_mode.active() is True, "by itself: nobody else ever signed in here"
    assert _sign_in(client).json()["authenticated"] is True


def test_a_kept_sign_in_comes_back_with_the_pin(server) -> None:
    client = _client()
    _start()
    assert _sign_in(client, remember=True).status_code == 200
    chosen = client.put(
        "/api/v1/auth/screen/pin", json={"pin": PIN, "password": PASSWORD}, headers=HEADERS
    )
    assert chosen.status_code == 200, chosen.text
    _close(client)

    _start()
    back = client.post("/api/v1/auth/resume", json={"pin": PIN}, headers=HEADERS)

    assert back.status_code == 200, back.text
    assert back.json()["authenticated"] is True


def test_the_five_minute_check_finds_them_signed_in(server) -> None:
    client = _client()
    _start()
    _sign_in(client)

    with session_scope() as session:
        report = center_keepalive.run(session)

    assert (report["checked"], report["online"]) == (1, 1)
    assert _state(client)["authenticated"] is True


def test_the_sign_in_screen_is_told_and_offers_nothing_the_server_would_have_to_do(server) -> None:
    client = _client()
    _set_up_here(client)
    assert _state(client)["local_mode"] is False
    assert _state(client)["password_reset_url"]

    _start()

    state = _state(client)
    assert state["local_mode"] is True
    assert state["password_reset_url"] is None, "that page is on the closed server"
    assert state["browser_sign_in_ready"] is False, "and so is the browser's way in"


# ---------------------------------------------------------------------- the server is back


def test_with_the_sign_in_server_there_a_new_pc_signs_in_through_it(server) -> None:
    server.reachable = True

    for mode in ("always", "when-closed"):
        _start(mode)
        assert local_mode.active() is False, mode

    assert _sign_in(_client(), code=server.code(OWNER)).status_code == 200
    assert ("POST", "/desktop/sign-in") in [(m, p) for m, p, _ in server.requests]


def test_asking_whether_it_is_there_tells_it_nothing(server) -> None:
    server.reachable = True

    _start()

    (asked,) = server.sent
    assert (asked.method, asked.url.path) == ("GET", "/api/v1/center/jwks")
    assert not asked.content and not asked.url.query
    assert not {"authorization", "dpop", "cookie"} & {name.lower() for name in asked.headers}


@pytest.mark.parametrize("instead", ["a gateway error", "another site"])
def test_a_page_that_is_not_the_sign_in_server_is_not_taken_for_it(server, instead) -> None:
    """A parked name, or a new server whose website is not up yet, answers with a page."""
    server.reachable = True
    if instead == "a gateway error":
        server.failing = True
    else:
        page = httpx.MockTransport(lambda _: httpx.Response(200, text="<html>Coming soon</html>"))
        gateway.use_transport_for_tests(page)

    _start()

    assert local_mode.active() is True


def test_when_it_is_back_the_same_email_keeps_everything_on_this_pc(server) -> None:
    client = _client()
    _set_up_here(client)
    made_here = _person()
    server.reachable = True

    said = _start()
    assert local_mode.active() is False
    assert "answers again" in said and "same email" in said
    answer = _sign_in(client, code=server.code(OWNER))

    assert answer.json()["authenticated"] is True, answer.text
    person = _person()
    assert (person.id, person.role) == (made_here.id, UserRole.OWNER)
    assert person.website_account_id, "the website has said who this is"
    # And from now on the sign-in server is asked: a second closing is the seven days' to bridge.
    _close(client)
    server.reachable = False
    _start()
    assert local_mode.active() is False


def test_another_password_at_the_website_opens_the_vault_with_the_one_used_here(server) -> None:
    client = _client()
    _set_up_here(client)
    server.member(OWNER, "the-website-passw0rd")
    server.reachable = True
    _start()

    first = _sign_in(client, password="the-website-passw0rd", code=server.code(OWNER)).json()
    assert first["vault_required"] is True
    opened = client.post(
        "/api/v1/auth/vault",
        json={"pending_id": first["vault_pending_id"], "passphrase": PASSWORD},
        headers=HEADERS,
    )

    assert opened.status_code == 200, opened.text
    assert opened.json()["authenticated"] is True


# --------------------------------------------------------------------------- start.bat local


def test_asked_for_it_lets_in_whom_the_server_vouched_for_while_that_is_closed(server) -> None:
    client = _client()
    _signed_in_through(server, client)
    with session_scope() as session:
        session.scalar(select(User)).center_contact_at = utcnow() - timedelta(days=30)

    said = _start("always")

    assert local_mode.active() is True
    assert "local mode" in said
    assert _sign_in(client, password="not-the-passw0rd").status_code == 401
    assert _sign_in(client).json()["authenticated"] is True


def test_the_seven_days_are_counted_from_the_servers_own_last_word(server) -> None:
    """Local mode is not the sign-in server: a sign-in under it does not start the days again."""
    client = _client()
    _signed_in_through(server, client)
    # Whole seconds: the database keeps no more than milliseconds of a moment.
    long_ago = (utcnow() - timedelta(days=30)).replace(microsecond=0)
    with session_scope() as session:
        session.scalar(select(User)).center_contact_at = long_ago

    _start("always")
    _sign_in(client)
    with session_scope() as session:
        center_keepalive.run(session)
    assert _person().center_contact_at == long_ago

    _close(client)
    _start()
    assert _sign_in(client).json()["code"] == "auth.center_unreachable"


def test_a_sign_in_the_server_gave_is_not_refused_nor_spent(server) -> None:
    """Only the server can say whether its own token still stands, so nobody says it here."""
    client = _client()
    _signed_in_through(server, client, remember=True)

    _start("always")
    back = client.post("/api/v1/auth/resume", json={"password": PASSWORD}, headers=HEADERS)
    assert back.status_code == 200, back.text
    _close(client)

    server.reachable = True
    _start()
    again = client.post("/api/v1/auth/resume", json={"password": PASSWORD}, headers=HEADERS)
    assert again.status_code == 200, "the kept sign-in is still the server's to renew"


def test_serve_asks_before_it_opens_the_window_and_says_what_it_found(monkeypatch, capsys) -> None:
    from app.server import cli, serving

    order: list[str] = []
    monkeypatch.setattr(local_mode, "begin", lambda mode: order.append(mode) or ["  what it said"])
    monkeypatch.setattr(cli, "_open_when_listening", lambda *a, **k: order.append("window"))
    monkeypatch.setattr(serving, "run", lambda *a, **k: order.append("served"))

    assert cli.main(["serve", "--open", "--local", "when-closed"]) == 0
    assert order == ["when-closed", "window", "served"]
    assert "what it said" in capsys.readouterr().out

    order.clear()
    assert cli.main(["serve"]) == 0
    assert order == ["never", "served"], "only start.bat asks for it"


def test_restart_as_administrator_keeps_the_word(server) -> None:
    """The window Windows opens for it has a new environment: the word goes along, or a PC that
    `start.bat local` started would come back asking for the sign-in server."""
    assert device_permissions.launcher_words() == "elevated"

    _start("always")
    assert device_permissions.launcher_words() == "elevated local"
    _restart()

    _start()
    assert local_mode.active() is True, "by itself: it needs no word to come back"
    assert device_permissions.launcher_words() == "elevated"

    restart = _code(_section(_text(START_BAT), "elevated_restart"))
    assert 'if /i "%~2"=="local" set "TGSELL_LOCAL_MODE=always"' in restart


def test_never_says_nothing_and_asks_nobody(server) -> None:
    server.reachable = True

    assert _start("never") == ""
    assert local_mode.active() is False
    assert server.requests == []


def test_start_bat_passes_the_word_on() -> None:
    text = _text(START_BAT)
    assert 'if /i "%~1"=="local" goto :local_verb' in text
    verb = _code(_section(text, "local_verb"))
    # A TGSELL_ name, so that it travels to the Administrator window with the others.
    assert verb.index('set "TGSELL_LOCAL_MODE=always"') < verb.index("goto :restart_verb")
    resolve = _code(_section(text, "resolve_local_mode"))
    assert 'set "LOCAL_MODE=when-closed"' in resolve
    assert 'for %%V in (always never) do if /i "%TGSELL_LOCAL_MODE%"=="%%V"' in resolve
    engine = _code(_section(text, "engine"))
    assert engine.index("call :resolve_local_mode") < engine.index("cli serve --open")
    assert 'serve --open --local "%LOCAL_MODE%"' in engine
    assert "start.bat local" in _section(text, "usage")
