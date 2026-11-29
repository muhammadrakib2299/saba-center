"""One sign-in for both sites: this app's half of the hand-off (**D128**).

The operator, 2026-11-18: *"if the user already login sabamobela.com this site as a admin and
also acces abnd permission for saba center then user need to the full saba center in this
https://center.sabamobela.com/"*.

The website's session cookie is its own host's, so the app never sees it. Instead the app
sends the browser to the sign-in server, which answers a browser that holds a good staff
session and the project's switch with a **code**, good once and for a minute; the app's server
exchanges the code for the tokens a sign-in on the form gives. An authorization-code flow with
PKCE, against the website's half as it was built (its commit ``7a3cc44``; the test double in
``fake_center.py`` answers as that does).

Server mode only. The refusals come first: this is a second way in, and every one of them is a
way past the first if it is wrong.

What the hand-off does with the person is what the form does: they are found by their address,
or made — the first person ever linked here is the owner, as on the form. What it does **not**
do is know their password. A person made this way has none here, so anything that asks them to
prove one (choosing the PIN the app asks everybody for, a new recovery key) fails, in words,
until they have signed in on the form once. And it opens nothing: a new installation's first
sign-in, which makes the vault and shows its recovery key, is on the form; a shut vault is
opened by a person, on the form. So a session at the website is never by itself a way into
what is kept here: the PIN, or the form, still stands between.
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fake_center import challenge_of
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.domain.states import UserRole
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, LoginEvent, SettingRow, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, users, vault_keys
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
START = "/api/v1/auth/handoff/start"
BACK = "/api/v1/auth/handoff/callback"
SESSION = "/api/v1/auth/session"

OWNER = "owner@example.test"
MEMBER = "member@example.test"
NEWCOMER = "newcomer@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "a-members-passw0rd"
PIN = "24680"

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
ELSEWHERE = "198.41.0.4"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    secrets_mod._machine_pepper.cache_clear()
    yield
    _restart()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(MEMBER, THEIRS, display_name="Sam Member")
    center_gateway.member(NEWCOMER, THEIRS)
    return center_gateway


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _browser(address: str = STRANGER) -> TestClient:
    """A browser on the internet, as the app sees it: through the proxy, with its own jar."""
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = address
    return client


def _on_this_machine() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _on_the_form(client: TestClient, fake, email: str, password: str) -> httpx.Response:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": fake.code(email)},
        headers=HEADERS,
    )


def _somebody_is_in(fake, email: str = OWNER, password: str = PASSWORD) -> TestClient:
    """A person signed in on the form: known here from now on, and the vault open."""
    inside = _browser(ELSEWHERE)
    answer = _on_the_form(inside, fake, email, password)
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True, answer.text
    return inside


def _sent_off(client: TestClient) -> tuple[str, str]:
    """Start a hand-off in this browser: the state and the challenge it was sent away with."""
    answer = client.get(START, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    asked = parse_qs(urlsplit(answer.headers["location"]).query)
    return asked["state"][0], asked["code_challenge"][0]


def _comes_back(client: TestClient, **query: str) -> httpx.Response:
    return client.get(BACK, params=query, follow_redirects=False)


def _ended_at(answer: httpx.Response) -> str | None:
    """Where a hand-off ended: ``None`` for the app itself, else the reason the gate is given."""
    assert answer.status_code == 303, answer.text
    where = urlsplit(answer.headers["location"])
    assert (where.scheme, where.netloc, where.path) == ("", "", "/"), answer.headers["location"]
    return parse_qs(where.query).get("signin", [None])[0]


def _hand_off(client: TestClient, fake, email: str) -> httpx.Response:
    """The whole round for a browser signed in at the website as ``email``."""
    state, challenge = _sent_off(client)
    return _comes_back(client, code=fake.hand_off(email, challenge), state=state)


def _signed_in(client: TestClient) -> bool:
    return client.get(SESSION).json()["authenticated"] is True


def _person(email: str) -> User | None:
    with session_scope() as session:
        found = session.scalar(select(User).where(User.email_key == email))
        if found is not None:
            session.expunge(found)
        return found


# ------------------------------------------------------------------ a PC is as it was


def test_on_a_pc_there_is_no_hand_off(fake) -> None:
    """One sign-in for both sites is a server's. A PC answers its own machine and nobody else:
    there is no second site for it to share a sign-in with."""
    ensure_schema()
    client = _on_this_machine()

    assert client.get(START, follow_redirects=False).status_code == 404
    assert _comes_back(client, code="anything", state="anything").status_code == 404
    assert client.get(SESSION).json()["handoff_offered"] is False
    assert fake.requests == []


def test_a_server_offers_it_to_whoever_is_at_the_door(server) -> None:
    assert _browser().get(SESSION).json()["handoff_offered"] is True


# ------------------------------------------------------------------ the way out


def test_the_browser_is_sent_to_the_sign_in_server_and_to_nowhere_else(server) -> None:
    """Under the gateway address this app was given, with this app's project and nothing the
    caller chose. A stranger gets exactly this too, and it tells them nothing."""
    client = _browser()

    answer = client.get(
        START + "?next=https://elsewhere.example&project=other", follow_redirects=False
    )

    assert answer.status_code == 303
    where = urlsplit(answer.headers["location"])
    assert (where.scheme, where.netloc, where.path) == (
        "https",
        "center.test",
        "/api/v1/center/authorize",
    )
    asked = parse_qs(where.query)
    assert set(asked) == {"project", "state", "code_challenge"}
    assert asked["project"] == ["tg_sell"]
    # The shapes the sign-in server takes: anything else it answers 422 to.
    assert 43 <= len(asked["state"][0]) <= 128
    assert len(asked["code_challenge"][0]) == 43
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["referrer-policy"] == "no-referrer"


def test_the_state_rides_in_a_cookie_only_the_way_back_reads(server) -> None:
    answer = _browser().get(START, follow_redirects=False)

    state = parse_qs(urlsplit(answer.headers["location"]).query)["state"][0]
    cookie = answer.headers["set-cookie"]
    lowered = cookie.lower()
    assert f"tgsell_handoff={state}" in cookie
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=lax" in lowered
    assert "path=/api/v1/auth/handoff" in lowered
    assert "max-age=300" in lowered


def test_the_verifier_stays_on_the_server(server) -> None:
    """What is sent away is the challenge. The verifier that answers it is in this process's
    memory and nowhere a browser, a link or a log can carry it."""
    client = _browser()

    answer = client.get(START, follow_redirects=False)

    state, challenge = (
        parse_qs(urlsplit(answer.headers["location"]).query)[key][0]
        for key in ("state", "code_challenge")
    )
    verifier = auth._handoffs[state].verifier
    assert challenge_of(verifier) == challenge
    assert verifier not in answer.headers["location"]
    assert verifier not in answer.headers["set-cookie"]


def test_the_ones_waiting_are_bounded(server) -> None:
    """Anybody may start one, so the number waiting is capped: the oldest give way, and the
    newest — the person actually signing in — still finishes."""
    client = _browser()
    for _ in range(auth.MAX_WAITING_HANDOFFS + 25):
        client.get(START, follow_redirects=False)

    assert len(auth._handoffs) <= auth.MAX_WAITING_HANDOFFS
    state, _ = _sent_off(client)
    assert state in auth._handoffs


# ------------------------------------------------------------------ what must not work


def test_coming_back_with_no_state_or_another_browsers_ends_at_the_gate(server, fake) -> None:
    """The state is what ties the way back to the browser that was sent away. Without the
    cookie, without the parameter, or with one that is not this browser's, nothing is
    exchanged: a code somebody was given is not a sign-in for whoever pastes its link."""
    _somebody_is_in(fake)
    theirs = _browser()
    state, challenge = _sent_off(theirs)
    code = fake.hand_off(OWNER, challenge)
    another = _browser()
    _sent_off(another)  # a hand-off of its own, with another state in its cookie

    no_cookie = _comes_back(_browser(), code=code, state=state)
    no_state = _comes_back(theirs, code=code)
    not_theirs = _comes_back(another, code=code, state=state)

    for answer in (no_cookie, no_state, not_theirs):
        assert _ended_at(answer) == "expired"
        assert "tgsell_session" not in answer.headers.get("set-cookie", "")
    assert fake.exchanges() == []
    assert not _signed_in(another)


def test_a_state_is_good_once(server, fake) -> None:
    """Used, it is gone — whether it ended in a session or not. The same link opened again,
    with the same code or a new one, exchanges nothing."""
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    first = _comes_back(client, code=fake.hand_off(OWNER, challenge), state=state)
    assert _ended_at(first) is None
    asked = len(fake.exchanges())

    again = _comes_back(client, code=fake.hand_off(OWNER, challenge), state=state)

    assert _ended_at(again) == "expired"
    assert len(fake.exchanges()) == asked


def test_a_state_runs_out(server, fake, monkeypatch) -> None:
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    monkeypatch.setattr(auth, "HANDOFF_TTL", timedelta(seconds=0))

    answer = _comes_back(client, code=fake.hand_off(OWNER, challenge), state=state)

    assert _ended_at(answer) == "expired"
    assert fake.exchanges() == []


@pytest.mark.parametrize(
    ("said", "reason"),
    [("access_denied", "denied"), ("temporarily_unavailable", "busy"), ("something_new", "failed")],
)
def test_what_the_sign_in_server_refused_ends_in_words(server, fake, said, reason) -> None:
    """The website sends the browser back with ``error`` when the account has no switch for
    this app, or when it is asked too often. Neither is exchanged for anything."""
    client = _browser()
    state, _ = _sent_off(client)

    answer = _comes_back(client, error=said, state=state)

    assert _ended_at(answer) == reason
    assert fake.exchanges() == []
    assert not _signed_in(client)


def test_an_error_nobody_was_sent_away_for_is_not_believed(server, fake) -> None:
    """A link somebody made, ``…/callback?error=access_denied``, with no hand-off of this
    browser's behind it: it gets the answer every stray way back gets."""
    answer = _comes_back(_browser(), error="access_denied", state="x" * 43)

    assert _ended_at(answer) == "expired"


@pytest.mark.parametrize(
    ("make_it", "reason"),
    [
        (lambda fake, code: fake.hand_offs.pop(code), "expired"),  # unknown
        (lambda fake, code: setattr(fake.hand_offs[code], "expired", True), "expired"),
        (lambda fake, code: setattr(fake.hand_offs[code], "used", True), "expired"),
        (lambda fake, code: setattr(fake.members[OWNER], "suspended", True), "suspended"),
        (lambda fake, code: setattr(fake.members[OWNER], "switched_on", False), "denied"),
        (lambda fake, code: setattr(fake, "throttled", True), "busy"),
        (lambda fake, code: setattr(fake, "failing", True), "unreachable"),
        (lambda fake, code: setattr(fake, "reachable", False), "unreachable"),
    ],
    ids=["unknown", "run-out", "used", "suspended", "switched-off", "rationed", "broken", "away"],
)
def test_each_refusal_of_the_exchange_ends_in_words_and_no_session(
    server, fake, make_it, reason
) -> None:
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    code = fake.hand_off(OWNER, challenge)
    make_it(fake, code)

    answer = _comes_back(client, code=code, state=state)

    assert _ended_at(answer) == reason
    assert "tgsell_session" not in answer.headers.get("set-cookie", "")
    fake.reachable, fake.failing, fake.throttled = True, False, False
    assert not _signed_in(client)


def test_a_project_the_sign_in_server_does_not_know_ends_in_words(
    server, fake, monkeypatch
) -> None:
    from app.server.infra import center as gateway

    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    code = fake.hand_off(OWNER, challenge)
    monkeypatch.setattr(gateway, "PROJECT", "not_registered")

    assert _ended_at(_comes_back(client, code=code, state=state)) == "unknown_app"


def test_an_exchange_is_never_tried_twice(server, fake) -> None:
    """A code shown a second time ends the session its first use opened (the website's rule),
    so an exchange that got no answer is not sent again: the person starts over instead."""
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    code = fake.hand_off(OWNER, challenge)
    fake.reachable = False

    lost = _comes_back(client, code=code, state=state)
    fake.reachable = True
    again = _comes_back(client, code=code, state=state)

    assert _ended_at(lost) == "unreachable"
    assert _ended_at(again) == "expired"
    assert fake.exchanges() == []
    assert fake.hand_offs[code].used is False


def test_an_address_that_keeps_coming_back_wrong_is_stopped(server, fake) -> None:
    """The rule the form has on a server (D125): an address that goes on failing waits,
    before the sign-in server is asked again — and it is the same count, so the two ways in
    cannot be played against each other."""
    _somebody_is_in(fake)
    guesser = _browser(STRANGER)
    for _ in range(auth.ADDRESS_FAILURES_FACTOR * 5):
        state, _challenge = _sent_off(guesser)
        assert _ended_at(_comes_back(guesser, code="a-code-nobody-gave", state=state)) == "expired"
    asked = len(fake.requests)

    state, challenge = _sent_off(guesser)
    stopped = _comes_back(guesser, code=fake.hand_off(OWNER, challenge), state=state)
    on_the_form = _on_the_form(guesser, fake, OWNER, PASSWORD)

    assert _ended_at(stopped) == "wait"
    assert on_the_form.status_code == 429
    assert len(fake.requests) == asked, "the sign-in server was asked for a stopped address"
    # Somebody else, somewhere else, is not held up by it.
    assert _ended_at(_hand_off(_browser("203.0.114.9"), fake, OWNER)) is None


# ------------------------------------------------------------------ nobody is made, nothing opened


def test_a_new_installation_is_first_signed_in_to_on_the_form(server, fake) -> None:
    """The first sign-in makes the vault and shows its recovery key, once. A redirect has
    nowhere to show it, and whoever arrives first by one would own the installation."""
    client = _browser()

    answer = _hand_off(client, fake, OWNER)

    assert _ended_at(answer) == "new_installation"
    assert not _signed_in(client)
    with session_scope() as session:
        assert session.scalar(select(User)) is None
        assert auth.is_initialised(session) is False
    # The session the exchange opened at the sign-in server is ended, not left behind.
    assert fake.live_sessions(OWNER) == []


def test_somebody_new_here_is_made_as_the_form_makes_them(server, fake) -> None:
    """Somebody the sign-in server vouches for whom this installation has never seen is found
    by nobody, so they are made — a member, because somebody here is linked already — and
    signed in. With no password known: the hand-off never saw one."""
    _somebody_is_in(fake)
    client = _browser()

    answer = _hand_off(client, fake, NEWCOMER)

    assert _ended_at(answer) is None
    state = client.get(SESSION).json()
    assert state["authenticated"] is True
    assert state["user"]["email"] == NEWCOMER
    assert state["password_known"] is False
    made = _person(NEWCOMER)
    assert made is not None
    assert made.role == UserRole.MEMBER
    assert made.center_linked_at is not None
    assert users.password_known(made) is False
    with session_scope() as session:
        # No password, so no copy of the vault's key under one.
        assert vault_keys.copy_of(session, session.get(User, made.id)) is None
        created = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "user.created")
        ).all()
        assert created[-1].after["via"] == "handoff"


def test_the_first_person_ever_linked_is_the_owner(server, fake) -> None:
    """As on the form (`_link_member`): an installation with a vault and nobody linked to the
    sign-in server yet is owned by the first person who comes in, and the next is a member."""
    with session_scope() as session:
        auth.create_vault(session)  # a vault, and nobody linked: the vault is open
    first, second = _browser(), _browser(ELSEWHERE)

    assert _ended_at(_hand_off(first, fake, OWNER)) is None
    assert _ended_at(_hand_off(second, fake, MEMBER)) is None

    assert _person(OWNER).role == UserRole.OWNER
    assert _person(MEMBER).role == UserRole.MEMBER


def test_what_asks_for_a_password_says_to_sign_in_on_the_form_once(server, fake) -> None:
    """A person made by the hand-off has no password here. What asks for one says why it
    cannot, and what to do; after one sign-in on the form it works, and their own copy of the
    vault's key is made then.

    Until 2026-11-19 the first thing that asked was the PIN every person chose before the app
    opened. A server has no screen lock now (**D178**), so the newcomer is in the app at once;
    what is left that asks for their password here is giving a PIN up, and making a vault key.
    """
    _somebody_is_in(fake)
    client = _browser()
    assert _ended_at(_hand_off(client, fake, NEWCOMER)) is None
    # In the app, with no PIN and nothing asking for one.
    state = client.get(SESSION).json()
    assert (state["authenticated"], state["screen_locked"]) == (True, False)
    assert client.get("/api/v1/state").status_code == 200

    refused = client.request(
        "DELETE", "/api/v1/auth/screen/pin", json={"password": THEIRS}, headers=HEADERS
    )

    assert refused.status_code == 401, refused.text
    said = refused.json()["detail"]
    assert "website" in said
    assert "sign in here once" in said.lower()

    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    assert _on_the_form(client, fake, NEWCOMER, THEIRS).json()["authenticated"] is True
    assert client.get(SESSION).json()["password_known"] is True
    answered = client.request(
        "DELETE", "/api/v1/auth/screen/pin", json={"password": THEIRS}, headers=HEADERS
    )
    assert answered.status_code == 200, answered.text
    with session_scope() as session:
        person = session.scalar(select(User).where(User.email_key == NEWCOMER))
        assert users.password_known(person) is True
        assert vault_keys.is_current(session, person)


def test_a_person_from_before_the_sign_in_server_is_found_and_linked(server, fake) -> None:
    """An account made here before people signed in through the sign-in server is found by
    its address, keeps its name, role and password, and is linked — as on the form."""
    _somebody_is_in(fake)
    with session_scope() as session:
        before = users.create_user(
            session,
            username="sam",
            email=MEMBER,
            password="a-local-passw0rd-of-old",
            role=UserRole.ADMIN,
            actor=None,
        )
        before_id = before.id
    client = _browser()

    assert _ended_at(_hand_off(client, fake, MEMBER)) is None

    found = _person(MEMBER)
    assert found is not None
    assert found.id == before_id
    assert found.role == UserRole.ADMIN
    assert found.center_linked_at is not None
    assert users.password_known(found) is True


def test_nobody_is_made_while_the_vault_is_shut(server, fake) -> None:
    """A hand-off that cannot end in a session makes nobody: a shut vault stops it before a
    row is written, so whoever arrives first cannot become anything here that way."""
    inside = _somebody_is_in(fake)
    assert inside.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    client = _browser()

    answer = _hand_off(client, fake, NEWCOMER)

    assert _ended_at(answer) == "vault_shut"
    assert _person(NEWCOMER) is None
    assert fake.live_sessions(NEWCOMER) == []


@pytest.mark.parametrize(
    ("state", "code"),
    [
        ("s" * 400, "c" * 43),  # a state far longer than any this app makes
        ("short", "c" * 43),  # and one far shorter
        (None, "<script>"),  # a code no sign-in server makes
        (None, "c" * 400),
    ],
    ids=["long-state", "short-state", "odd-code", "long-code"],
)
def test_a_misshapen_way_back_ends_at_the_gate_and_not_in_an_error(
    server, fake, state, code
) -> None:
    """Whatever arrives at the way back, the answer is the gate with a reason — never an
    error page — and a code of a shape the sign-in server never gives is not sent to it."""
    _somebody_is_in(fake)
    client = _browser()
    sent_with, _ = _sent_off(client)

    answer = _comes_back(client, state=state or sent_with, code=code)

    assert _ended_at(answer) == "expired"
    assert fake.exchanges() == []


def test_somebody_switched_off_here_stays_out(server, fake) -> None:
    _somebody_is_in(fake)
    _somebody_is_in(fake, MEMBER, THEIRS)
    with session_scope() as session:
        session.scalar(select(User).where(User.email_key == MEMBER)).active = False
    client = _browser()

    answer = _hand_off(client, fake, MEMBER)

    assert _ended_at(answer) == "switched_off"
    assert not _signed_in(client)


def test_a_shut_vault_is_opened_by_a_person_on_the_form(server, fake) -> None:
    """With nobody signed in the vault is shut, and the hand-off carries nothing that could
    open it. It ends at the form, which says so; nothing is opened and nobody is signed in."""
    inside = _somebody_is_in(fake)
    assert inside.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    assert secret_box.unlocked is False
    client = _browser()

    answer = _hand_off(client, fake, OWNER)

    assert _ended_at(answer) == "vault_shut"
    assert secret_box.unlocked is False
    assert not _signed_in(client)
    assert fake.live_sessions(OWNER) == []


# ------------------------------------------------------------------ what must work


def test_somebody_known_here_arrives_signed_in(server, fake) -> None:
    _somebody_is_in(fake)
    client = _browser()

    answer = _hand_off(client, fake, OWNER)

    assert _ended_at(answer) is None
    # The session cookie, exactly as the form sets it on a server.
    cookies = [c for c in answer.headers.get_list("set-cookie") if c.startswith("tgsell_session=")]
    assert len(cookies) == 1
    lowered = cookies[0].lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/api" in lowered
    assert "max-age" not in lowered
    state = client.get(SESSION).json()
    assert state["authenticated"] is True
    assert state["user"]["email"] == OWNER
    assert client.get("/api/v1/state").status_code == 200
    # What the sign-in server gave is kept as a sign-in on the form keeps it.
    owner = _person(OWNER)
    assert owner is not None
    assert owner.center_refresh_enc is not None
    assert center_service.access_token(owner.id) is not None
    assert len(fake.live_sessions(OWNER)) == 2  # the form's, and this one


def test_it_is_written_down_as_a_hand_off(server, fake) -> None:
    _somebody_is_in(fake)

    assert _ended_at(_hand_off(_browser(), fake, OWNER)) is None

    with session_scope() as session:
        newest = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "auth.login")
            .order_by(AuditEvent.id.desc())
        ).first()
        assert newest is not None
        assert newest.after["via"] == "handoff"
        assert newest.after["ip"] == STRANGER
        written = session.scalars(select(LoginEvent).order_by(LoginEvent.id.desc())).first()
        assert written is not None
        assert (written.identifier, str(written.status)) == (OWNER, "success")


def test_on_a_server_no_pin_stands_after_the_hand_off(server, fake) -> None:
    """The screen lock is the desktop app's (**D178**, the owner, 2026-11-19: "in this site we
    don't need the screen lock, keep this in the desktop app"). Until that day a person who had
    a PIN arrived from the website with the curtain drawn, as after any sign-in (§217). On a
    server a PIN is now neither taken nor asked for: one chosen there before is left in the
    database, and the hand-off ends in the app. What stands between an open website session
    and this app is the website's own sign-in: its password, its authenticator code, and the
    switch that lets the account in here.
    """
    inside = _somebody_is_in(fake)
    refused = inside.put(
        "/api/v1/auth/screen/pin", json={"pin": PIN, "password": PASSWORD}, headers=HEADERS
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "server.pc_only"), refused.text
    # A PIN from before that day, as the database of the copy on the server may hold one.
    with session_scope() as session:
        owner = session.scalar(select(User).where(User.email_key == OWNER))
        auth.set_screen_pin(session, owner, PIN)
    client = _browser()

    assert _ended_at(_hand_off(client, fake, OWNER)) is None

    state = client.get(SESSION).json()
    assert state["authenticated"] is True
    assert state["screen_locked"] is False
    assert client.get("/api/v1/state").status_code == 200


def test_the_way_back_leaves_nothing_of_the_hand_off_behind(server, fake) -> None:
    """Whatever it ended in: the cookie that carried the state is taken back, and neither
    answer may be kept by anything between the server and the screen."""
    _somebody_is_in(fake)
    client = _browser()

    good = _hand_off(client, fake, OWNER)
    bad = _comes_back(_browser(), code="x", state="y" * 43)

    for answer in (good, bad):
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["referrer-policy"] == "no-referrer"
        cleared = [
            c for c in answer.headers.get_list("set-cookie") if c.startswith("tgsell_handoff=")
        ]
        assert cleared, answer.headers.get_list("set-cookie")
        assert 'tgsell_handoff="";' in cleared[0] or "tgsell_handoff=;" in cleared[0]
        assert "max-age=0" in cleared[0].lower()


def test_neither_the_code_nor_the_verifier_is_written_anywhere(server, fake, capsys) -> None:
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    verifier = auth._handoffs[state].verifier
    code = fake.hand_off(OWNER, challenge)
    capsys.readouterr()

    assert _ended_at(_comes_back(client, code=code, state=state)) is None
    refused_state, refused_challenge = _sent_off(client)
    refused_verifier = auth._handoffs[refused_state].verifier
    refused_code = fake.hand_off(OWNER, refused_challenge)
    fake.hand_offs[refused_code].expired = True
    assert _ended_at(_comes_back(client, code=refused_code, state=refused_state)) == "expired"

    with session_scope() as session:
        everything_kept = [
            *(str(row.value) for row in session.scalars(select(SettingRow))),
            *(
                f"{row.after} {row.before} {row.note}"
                for row in session.scalars(select(AuditEvent))
            ),
            *(f"{row.reason} {row.identifier}" for row in session.scalars(select(LoginEvent))),
        ]
    said = capsys.readouterr()
    for kept in (*everything_kept, said.out, said.err):
        for secret in (code, verifier, state, refused_code, refused_verifier, refused_state):
            assert secret not in kept


def test_the_exchange_carries_what_the_sign_in_server_asks_for(server, fake) -> None:
    """The body the website's ``/handoff/exchange`` takes: the project, the code, the verifier
    that answers the challenge, and this installation's name for itself."""
    _somebody_is_in(fake)
    client = _browser()
    state, challenge = _sent_off(client)
    code = fake.hand_off(OWNER, challenge)

    assert _ended_at(_comes_back(client, code=code, state=state)) is None

    (sent,) = fake.exchanges()
    assert set(sent) == {"project", "code", "code_verifier", "device"}
    assert (sent["project"], sent["code"]) == ("tg_sell", code)
    assert challenge_of(sent["code_verifier"]) == challenge
    assert set(sent["device"]) == {"reference", "name", "platform", "architecture", "version"}
