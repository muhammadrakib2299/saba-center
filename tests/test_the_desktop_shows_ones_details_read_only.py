"""On the desktop app a person's own details are read-only (2026-11-25).

The owner: "in the sidebar bottom keep only the logged-in user's information, read-only -- the
user can't edit anything; keep edit, update, all those actions in center.sabamobela.com". The
screens of a PC do not offer the change (`onAServer.ts`, SITE_ONLY); its server refuses it too
(`deps.site_only`), in one sentence that names where it is made. Reading them stays. On the
copy on the server the same requests still change them, and a PC's session says where its
person goes to do it.
"""

from __future__ import annotations

import base64
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"

#: A 1x1 PNG: a picture the avatar route would take, so a refusal is the guard's and not the file's.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

#: (verb, address, what the sentence names, the request's own body).
THE_CHANGES = [
    (
        "PATCH",
        "/api/v1/me",
        "Your name, username, email or phone",
        {"json": {"full_name": "Someone Else"}},
    ),
    (
        "PUT",
        "/api/v1/me/avatar",
        "Your profile picture",
        {"files": {"file": ("me.png", PNG, "image/png")}},
    ),
    ("DELETE", "/api/v1/me/avatar", "Your profile picture", {}),
]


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
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _signed_in(client: TestClient, center_gateway) -> TestClient:
    center_gateway.member(OWNER, PASSWORD)
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    return client


def _on_this_pc() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _through_the_proxy() -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    return client


# ------------------------------------------------------------------ on a PC


@pytest.mark.parametrize(("method", "path", "what", "body"), THE_CHANGES)
def test_on_a_pc_changing_ones_details_is_refused_in_one_sentence(
    center_gateway, method, path, what, body
) -> None:
    client = _signed_in(_on_this_pc(), center_gateway)

    answer = client.request(method, path, headers=HEADERS, **body)

    assert answer.status_code == 409, answer.text
    refused = answer.json()
    assert refused["code"] == "pc.site_only", refused
    assert refused["detail"].startswith(what), refused["detail"]
    # Where it is made, named by the address this PC signs in through.
    site = urlsplit(get_settings().center_url).netloc
    assert refused["detail"].endswith(f"Change that at {site}."), refused["detail"]


def test_on_a_pc_the_details_are_still_read(center_gateway) -> None:
    client = _signed_in(_on_this_pc(), center_gateway)

    answer = client.get("/api/v1/me", headers=HEADERS)

    assert answer.status_code == 200, answer.text
    assert answer.json()["email"] == OWNER


def test_on_a_pc_nothing_was_changed_by_the_refusal(center_gateway) -> None:
    client = _signed_in(_on_this_pc(), center_gateway)
    before = client.get("/api/v1/me", headers=HEADERS).json()

    client.patch("/api/v1/me", headers=HEADERS, json={"full_name": "Someone Else"})

    assert client.get("/api/v1/me", headers=HEADERS).json()["full_name"] == before["full_name"]


def test_a_pcs_session_says_where_the_details_are_changed() -> None:
    session = _on_this_pc().get("/api/v1/auth/session").json()

    assert session["on_a_server"] is False
    assert session["account_url"] == f"{get_settings().center_url.rstrip('/')}/account"


# ------------------------------------------------------------------ on the server


def test_on_the_server_ones_details_still_change(server, center_gateway) -> None:
    client = _signed_in(_through_the_proxy(), center_gateway)

    answer = client.patch("/api/v1/me", headers=HEADERS, json={"full_name": "Someone Else"})

    assert answer.status_code == 200, answer.text
    assert answer.json()["full_name"] == "Someone Else"


def test_the_servers_session_sends_nobody_elsewhere(server) -> None:
    session = _through_the_proxy().get("/api/v1/auth/session").json()

    assert session["on_a_server"] is True
    assert session["account_url"] is None


# ---------------------------------------------- the address that signs one in (2026-11-25)


def test_on_the_server_the_email_a_person_signs_in_with_is_not_changed(
    server, center_gateway
) -> None:
    """The address is how a sign-in through Saba MoBeLa finds its person here. Changed in My
    account, the next sign-in found nobody and made a new member: the owner's role, and their
    copy of the vault key, were left on a row nobody could sign in to."""
    client = _signed_in(_through_the_proxy(), center_gateway)

    answer = client.patch(
        "/api/v1/me", headers=HEADERS, json={"email": "someone.else@example.test"}
    )

    assert answer.status_code == 409, answer.text
    assert "Saba MoBeLa" in answer.json()["detail"]
    assert client.get("/api/v1/me", headers=HEADERS).json()["email"] == OWNER
    again = _signed_in(_through_the_proxy(), center_gateway)
    me = again.get("/api/v1/me", headers=HEADERS).json()
    assert (me["email"], me["role"]) == (OWNER, "owner")


def test_on_the_server_the_rest_of_the_form_still_saves_with_the_email_unchanged(
    server, center_gateway
) -> None:
    """The form sends every field back; the address it already had is no change."""
    client = _signed_in(_through_the_proxy(), center_gateway)

    answer = client.patch(
        "/api/v1/me", headers=HEADERS, json={"email": OWNER, "full_name": "Pat Owner"}
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["full_name"] == "Pat Owner"
