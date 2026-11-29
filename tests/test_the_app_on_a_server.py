"""The app on a server (**D125**).

The operator, 2026-11-18: *"we need to deedploy this app also in server inside this
https://center.sabamobela.com/"*, and then *"if the proeject is not ready to deploy then make
it ready first then deploy"*. Until that day the app answered the machine it runs on and
nobody else (`PRODUCT.md`, §193), and a good deal was safe only because of that.

**Server mode** is one setting, ``TGSELL_PUBLIC_URL``. With it the door moves from *which
machine* to *who*: the public address is answered, through the one proxy the server names, to
people who are signed in. Without it — every PC — nothing in this file applies, and the first
test here holds that.

The refusals come first. Each is something that used to be safe because no stranger could
send it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"  # the one proxy this server names
STRANGER = "93.184.216.34"  # somebody on the internet, as the proxy reports them
NEIGHBOUR = "172.28.0.33"  # another container on the server's network: not the proxy
HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    yield
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    # The pepper is read once per process. A server's must not be the next test's.
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _through_the_proxy(forwarded: str = STRANGER, host: str | None = None) -> TestClient:
    """A browser on the internet, as the app sees it: the proxy connects, and says who for."""
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = forwarded
    if host is not None:
        client.headers["host"] = host
    return client


def _around_the_proxy(peer: str = NEIGHBOUR, forwarded: str | None = None) -> TestClient:
    """Somebody who reached the app's own port without the proxy, using the public name."""
    client = TestClient(create_app(), base_url=PUBLIC, client=(peer, 40000))
    if forwarded is not None:
        client.headers["x-forwarded-for"] = forwarded
    return client


def _on_this_machine() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


# ------------------------------------------------------------------ a PC is as it was


def test_on_a_pc_the_public_name_is_refused_as_it_always_was() -> None:
    """No setting, no server mode: a request for any name but this machine's is turned away
    at the door, proxy or no proxy, exactly as before D125."""
    ensure_schema()

    answer = _through_the_proxy().get("/api/v1/auth/session")

    assert answer.status_code == 403
    assert answer.json()["code"] == "request.csrf"


def test_on_a_pc_the_session_cookie_is_as_it_was(center_gateway) -> None:
    center_gateway.member(OWNER, PASSWORD)
    ensure_schema()

    answer = _on_this_machine().post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )

    assert answer.status_code == 200, answer.text
    assert "secure" not in answer.headers["set-cookie"].lower()


# ------------------------------------------------------------------ what must not work


def test_around_the_proxy_the_public_name_opens_nothing(server) -> None:
    """Another container on the server's network, or a port left open by mistake: whoever
    did not come through the proxy is not the public."""
    answer = _around_the_proxy().get("/api/v1/auth/session")

    assert answer.status_code == 403


def test_a_forwarded_address_is_believed_only_from_the_proxy(server) -> None:
    """Anybody can write ``X-Forwarded-For``. Only the proxy's own word is taken for who is
    calling; a neighbour who says it is forwarding for this machine is still a neighbour."""
    client = _around_the_proxy(forwarded="127.0.0.1")
    client.headers["host"] = "127.0.0.1:8765"

    answer = client.post("/api/v1/system/window/stop", headers=HEADERS)

    assert answer.status_code == 403


def test_nothing_that_came_through_the_proxy_is_this_machine(server) -> None:
    """The dangerous mistake: a forwarded request counted as local. A request through the
    proxy is never local, whatever name it asks for and whatever address it carries."""
    client = _through_the_proxy(forwarded="127.0.0.1", host="127.0.0.1:8765")

    answer = client.post("/api/v1/system/window/stop", headers=HEADERS)

    assert answer.status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/system/window/stop"),
        ("POST", "/api/v1/system/shutdown"),
        ("GET", "/api/v1/system/code"),
    ],
)
def test_what_needs_no_sign_in_stays_this_machines_own(server, method, path) -> None:
    """Stopping the server asks nobody who they are, because only this machine could ask.
    On a server somebody else can. Those routes go on answering 127.0.0.1 and nobody else."""
    answer = _through_the_proxy().request(method, path, headers=HEADERS)

    assert answer.status_code == 403, answer.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/system/window/close"),
        ("POST", "/api/v1/system/window/open"),
    ],
)
def test_the_window_buttons_answer_nobody_on_a_server(server, method, path) -> None:
    """Stricter than this machine's own (`todo.md`, V2b): on a server there is no window, so
    the window buttons answer nobody at all — a stranger through the proxy, and the server's
    own 127.0.0.1 too — and say why, before anything asks where the call came from."""
    for client in (_through_the_proxy(), _on_this_machine()):
        answer = client.request(method, path, headers=HEADERS)

        assert answer.status_code == 409, answer.text
        assert answer.json()["code"] == "server.pc_only"


def test_a_stranger_gets_the_sign_in_and_nothing_behind_it(server) -> None:
    client = _through_the_proxy()

    door = client.get("/api/v1/auth/session")
    behind = client.get("/api/v1/state")

    assert door.status_code == 200
    assert door.json()["authenticated"] is False
    assert behind.status_code == 401
    assert behind.json()["code"] == "auth.locked"


def test_a_key_from_the_internet_delivers_accounts_and_does_nothing_else(server) -> None:
    """An API key asks for no password and no authenticator code. On a PC it reaches the whole
    API from that PC, and from any other device only the delivery routes. The public address
    is another device: letting the public *in* must not let a key *through*. Otherwise the
    sign-in would stop being the only wall the day one key leaked."""
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(
            session, name="partner", scopes=["imports.run", "inventory.write", "settings.manage"]
        ).token
    secret_box.unlock(b"12345678901234567890123456789012")
    client = _through_the_proxy()

    for method, path in [
        ("GET", "/api/v1/state"),
        ("GET", "/api/v1/accounts/stats"),
        ("GET", "/api/v1/imports/incoming"),
    ]:
        refused = client.request(method, path, headers={"x-api-key": token})
        assert refused.status_code == 401, (method, path, refused.status_code, refused.text)
        assert refused.json()["code"] == "auth.api_key", (method, path)
    # And what belongs to this machine alone is not a key's either. On a server device access
    # is not anybody's (V2b): it is refused, in one sentence, before a key is looked at.
    local_only = client.post("/api/v1/system/permissions", headers={"x-api-key": token})
    assert local_only.status_code == 409, local_only.text
    assert local_only.json()["code"] == "server.pc_only"

    # The delivery portal is what a key from elsewhere is for, and it still answers.
    assert client.get("/upload").status_code == 200


def test_on_a_server_nobody_signs_in_without_the_sign_in_server(server, center_gateway) -> None:
    """On a PC, a person who signed in this week may sign in on the password alone while the
    sign-in server cannot be reached (the seven offline days, D115): the PC may be offline, and
    whoever is at it is at the operator's desk. A server is never offline from its own
    neighbour, and whoever is at it is the internet. There the password alone opens nothing."""
    center_gateway.member(OWNER, PASSWORD)
    client = _through_the_proxy()
    first = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert first.status_code == 200, first.text
    secret_box.lock()
    auth.reset_for_tests()
    center_gateway.reachable = False

    again = _through_the_proxy().post(
        "/api/v1/auth/login", json={"identifier": OWNER, "password": PASSWORD}, headers=HEADERS
    )

    assert again.status_code == 503, again.text
    assert again.json()["code"] == "auth.center_unreachable"
    assert again.json().get("authenticated") is not True
    assert secret_box.unlocked is False


def test_a_server_does_not_open_its_vault_by_itself(monkeypatch) -> None:
    """``TGSELL_PASSPHRASE`` opens the vault at start-up with nobody signed in — a developer's
    convenience on a PC. On a server it would be an open vault behind a public door, so the
    two settings are refused together rather than one of them quietly winning."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    monkeypatch.setenv("TGSELL_PASSPHRASE", "a passphrase somebody left in the environment")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="TGSELL_PASSPHRASE"):
        get_settings()


@pytest.mark.parametrize(
    ("public", "proxy", "pepper", "says"),
    [
        ("http://center.example", PROXY, PEPPER, "https"),
        ("https://center.example/app", PROXY, PEPPER, "path"),
        ("https://center.example", "", PEPPER, "TGSELL_TRUSTED_PROXY"),
        ("https://center.example", "the-proxy", PEPPER, "IP address"),
        ("https://center.example", PROXY, "", "TGSELL_PEPPER"),
        ("https://center.example", PROXY, "too-short", "TGSELL_PEPPER"),
    ],
)
def test_half_a_server_mode_does_not_start(monkeypatch, public, proxy, pepper, says) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", public)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", proxy)
    monkeypatch.setenv("TGSELL_PEPPER", pepper)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match=says):
        get_settings()


def test_on_a_server_the_vaults_pepper_is_the_servers_own_secret(server, monkeypatch) -> None:
    """A PC keeps the pepper in Windows' keyring. A Linux server has none, and the app's
    fallback is a constant anybody can read in the source: a copy of the database would be
    as strong as a password and no stronger. On a server the pepper is a secret the server
    was given, and the keyring is not asked at all."""
    import keyring

    def never(*args, **kwargs):
        raise AssertionError("a server asked the keyring for its pepper")

    monkeypatch.setattr(keyring, "get_password", never)
    monkeypatch.setattr(keyring, "set_password", never)

    pepper = secrets_mod._machine_pepper()

    assert pepper == PEPPER.encode("utf-8")
    assert pepper != secrets_mod.NO_KEYRING_PEPPER


def test_a_pc_takes_no_pepper_from_its_environment(monkeypatch) -> None:
    """On a PC the pepper is the keyring's. A ``TGSELL_PEPPER`` left in a window there would
    quietly bind the vault to a line of text, so it is refused rather than half-obeyed."""
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="TGSELL_PEPPER"):
        get_settings()


def _guess(client: TestClient, email: str) -> int:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": "not-the-password", "code": "000000"},
        headers=HEADERS,
    ).status_code


def test_on_a_server_an_address_that_keeps_guessing_is_stopped(server, center_gateway) -> None:
    """On a PC every request is this machine, so counting wrong sign-ins per address locked
    the operator out of their own app and the count was removed (§193). On a server the
    addresses are other people's. One that goes on guessing — a different name each time, so
    no single name is locked — is stopped itself, before the sign-in server is asked again."""
    center_gateway.member(OWNER, PASSWORD)
    guesser = _through_the_proxy(forwarded=STRANGER)
    for n in range(auth.ADDRESS_FAILURES_FACTOR * 5):
        assert _guess(guesser, f"somebody{n}@example.test") == 401
    asked = len(center_gateway.requests)

    # Even the right password, from that address, waits.
    stopped = guesser.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )

    assert stopped.status_code == 429, stopped.text
    assert len(center_gateway.requests) == asked, (
        "the sign-in server was asked for a stopped address"
    )
    # Somebody else, somewhere else, is not held up by it.
    elsewhere = _through_the_proxy(forwarded="198.41.0.4").post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert elsewhere.status_code == 200, elsewhere.text


def test_on_a_pc_wrong_sign_ins_are_still_not_counted_per_address(center_gateway) -> None:
    """The reason the count was removed still holds on a PC: one address is everybody."""
    center_gateway.member(OWNER, PASSWORD)
    ensure_schema()
    client = _on_this_machine()
    for n in range(auth.ADDRESS_FAILURES_FACTOR * 5 + 5):
        assert _guess(client, f"somebody{n}@example.test") == 401

    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )

    assert answer.status_code == 200, answer.text


def test_a_stranger_is_told_nothing_about_the_inside(server, center_gateway) -> None:
    """Whether the vault is open and how many people are signed in were this machine's own
    business when only this machine could ask. A stranger at the public address learns what
    the sign-in screen needs — is there a sign-in to do — and nothing about the room behind it."""
    center_gateway.member(OWNER, PASSWORD)
    inside = _through_the_proxy()
    signed_in = inside.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert signed_in.status_code == 200, signed_in.text
    assert secret_box.unlocked is True

    stranger = _through_the_proxy().get("/api/v1/auth/session").json()
    health = _through_the_proxy().get("/api/v1/health")

    assert stranger["authenticated"] is False
    assert stranger["login_required"] is True
    assert stranger["unlocked"] is False  # it is open; that is not theirs to know
    assert stranger["sessions"] == 0
    assert health.status_code == 200
    assert set(health.json()) == {"status"}, "a stranger reads whether the app is up, no more"
    # The person inside still sees their own app.
    assert inside.get("/api/v1/auth/session").json()["unlocked"] is True
    assert "accounts" in inside.get("/api/v1/health").json()


# ------------------------------------------------------------------ what must work


def test_the_app_knows_who_is_really_calling(server) -> None:
    """The address a sign-in is counted against and written down under is the caller's own,
    not the proxy's — or everybody on the internet would be one address, called *Local*."""
    seen = _through_the_proxy().get("/api/v1/auth/session").json()

    assert seen["client_ip"] == STRANGER
    assert seen["client_label"] != "Local"


def test_only_the_proxys_own_word_about_the_caller_counts(server) -> None:
    """A browser may send an ``X-Forwarded-For`` of its own. The proxy adds the real address
    after it, so the last one is the one to believe."""
    seen = _through_the_proxy(forwarded=f"127.0.0.1, {STRANGER}").get("/api/v1/auth/session")

    assert seen.json()["client_ip"] == STRANGER


def test_a_person_signs_in_through_the_proxy_and_the_app_opens(server, center_gateway) -> None:
    center_gateway.member(OWNER, PASSWORD)
    client = _through_the_proxy()

    signed_in = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )

    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["authenticated"] is True
    # The cookie is the session: on a server it travels over HTTPS or not at all.
    assert "secure" in signed_in.headers["set-cookie"].lower()
    # And it is accepted from the public address, where a cookie used to be refused outright.
    state = client.get("/api/v1/state")
    assert state.status_code == 200, state.text


def test_this_machine_is_still_this_machine_on_a_server(server) -> None:
    """The container's own health check and ``stop`` come from 127.0.0.1 and go on working."""
    answer = _on_this_machine().get("/api/v1/system/code")

    assert answer.status_code == 200, answer.text


# ------------------------------------------------------------------ every door, tried

#: What a stranger at the public address is answered with something other than a refusal.
#: Each one is here on purpose, and a route that joins this list has to be put here by hand.
OPEN_TO_A_STRANGER = {
    # The interface itself: the page that draws the sign-in, and what the page loads.
    ("GET", "/"),
    ("GET", "/favicon.ico"),
    ("GET", "/{full_path:path}"),
    # Is there a sign-in to do — and nothing about the room behind it.
    ("GET", "/api/v1/auth/session"),
    # Is the app up — the status and nothing else.
    ("GET", "/api/v1/health"),
    # The delivery portal's own page, at both of its addresses. Delivering asks for a key.
    ("GET", "/upload"),
    ("GET", "/api/v1/imports/upload"),
    # Signing out, and locking, with no session: there is nothing of the caller's to end, and
    # nothing of anybody else's is touched. The test below holds that.
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/lock"),
    # One sign-in for both sites (D128): sending a browser to the sign-in server, and the way
    # back from it. Neither asks who is calling — the sign-in server is what says — and what
    # each gives a stranger is held by `test_one_sign_in_for_both_sites.py`: an address made of
    # this app's own settings, and the gate with a reason.
    ("GET", "/api/v1/auth/handoff/start"),
    ("GET", "/api/v1/auth/handoff/callback"),
}


def _every_route(app) -> list[tuple[str, str]]:
    """Every route the app answers, with its full address — the included routers too.

    FastAPI keeps a router the app included as one object, with its own routes inside and the
    prefix beside them, so a walk over ``app.routes`` alone sees a handful of routes and looks
    complete. The first version of this test did exactly that, and reported two open doors
    after trying four. The count at the end of the test, and the comparison with the API
    document, are there so that cannot happen quietly again.
    """
    from starlette.routing import Mount

    found: list[tuple[str, str]] = []

    def walk(routes, prefix: str = "") -> None:
        for route in routes:
            included = getattr(route, "original_router", None)
            if included is not None:
                context = getattr(route, "include_context", None)
                walk(included.routes, prefix + (getattr(context, "prefix", "") or ""))
                continue
            if isinstance(route, Mount):
                continue  # static files: the interface's own assets
            methods, path = getattr(route, "methods", None), getattr(route, "path", None)
            if methods and path is not None:
                for method in sorted(set(methods) - {"HEAD", "OPTIONS"}):
                    found.append((method, prefix + path))

    walk(app.routes)
    return found


def _concrete(path: str) -> str:
    """A route's path with something in each of its blanks."""
    import re

    return re.sub(r"\{[^}]+\}", "1", path)


def test_a_strangers_sign_out_and_lock_end_nobody_elses_session(server, center_gateway) -> None:
    """*Lock* drops the vault's key and ends every session — for an owner who asks. Asked by
    somebody with no session it must do nothing, or anybody on the internet could sign the
    whole team out and shut the vault whenever they liked."""
    center_gateway.member(OWNER, PASSWORD)
    inside = _through_the_proxy()
    signed_in = inside.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert signed_in.status_code == 200, signed_in.text
    stranger = _through_the_proxy(forwarded="198.41.0.4")

    assert stranger.post("/api/v1/auth/lock", headers=HEADERS).status_code == 200
    assert stranger.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200

    assert secret_box.unlocked is True
    assert inside.get("/api/v1/auth/session").json()["authenticated"] is True
    assert inside.get("/api/v1/state").status_code == 200


def test_a_stranger_who_tries_every_door_gets_through_none_but_the_listed(server) -> None:
    """The whole app was reachable only from the machine it ran on, so nobody had ever had to
    ask of each route *what does it say to a stranger?* On a server somebody will ask of all
    of them at once. Here that is done first: every route the app has, every method, as a
    stranger at the public address with no session — and a body, a header and a key that are
    not ours to give.

    A route may refuse (401, 403), not know the thing asked for (404, 405), or reject what was
    sent (400, 409, 413, 415, 422, 429). It may not answer. The few that do are listed above,
    and what they say is held by the tests before this one.
    """
    app = create_app()
    stranger = TestClient(app, base_url=PUBLIC, client=(PROXY, 40000))
    stranger.headers["x-forwarded-for"] = STRANGER
    refusals = {400, 401, 403, 404, 405, 409, 413, 415, 422, 429}

    answered: list[tuple[str, str, int]] = []
    for method, path in _every_route(app):
        if (method, path) in OPEN_TO_A_STRANGER:
            continue
        response = stranger.request(
            method,
            _concrete(path),
            headers=HEADERS,
            json={} if method not in ("GET", "DELETE") else None,
        )
        if response.status_code not in refusals:
            answered.append((method, path, response.status_code))

    assert answered == [], "a stranger was answered by:\n" + "\n".join(
        f"  {method} {path} -> {status}" for method, path, status in answered
    )
    # The walk is only worth what it covers. The API document is the framework's own list of
    # every operation; all of them must have been tried, and there are a great many.
    tried = set(_every_route(app))
    documented = {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        for method in item
        if method in ("get", "post", "put", "patch", "delete")
    }
    assert documented <= tried, f"not tried: {sorted(documented - tried)[:5]}"
    assert len(tried) > 250, f"the walk found only {len(tried)} routes"
