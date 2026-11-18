"""The server opens its own vault for a person the sign-in server vouches for (**D129**).

Since **D125** the copy on the server shuts its vault with the last session, as a PC does, and
only a person's own password opens it again — through their copy of its key (**D112**). One
sign-in for both sites (**D128**) brings no password, so a hand-off over a shut vault ended on
the form. ``TGSELL_SERVER_OPENS_VAULT`` is the other answer: while the vault is open, the server
keeps one more copy of its key, wrapped under a key derived from the server's own pepper
(``TGSELL_PEPPER``) and nothing in the data folder; when somebody the sign-in server has just
vouched for arrives — on the form or from the website — and the vault is shut, the server opens
it with that copy, and writes down that it did and for whom.

**The trade, in one line:** with it on, whoever holds both the data folder and the server's
environment file opens the vault without anybody's password. So it is **off unless set**, and
refused on a PC. The owner decided on 2026-11-18 to turn it on for the hosted copy; the code's
default stays off, so that no installation gets it without saying so.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, SettingRow, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, vault_keys
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
START = "/api/v1/auth/handoff/start"
BACK = "/api/v1/auth/handoff/callback"
SESSION = "/api/v1/auth/session"
COPY = "vault.server_copy"

OWNER = "owner@example.test"
MEMBER = "member@example.test"
NEWCOMER = "newcomer@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "a-members-passw0rd"

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
ELSEWHERE = "198.41.0.4"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"
ANOTHER_PEPPER = "another-secret-for-another-server-9876543210-abcdef"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(MEMBER, THEIRS, display_name="Sam Member")
    center_gateway.member(NEWCOMER, THEIRS)
    return center_gateway


def _be_a_server(monkeypatch, *, opens: str | None, pepper: str = PEPPER) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", pepper)
    if opens is None:
        monkeypatch.delenv("TGSELL_SERVER_OPENS_VAULT", raising=False)
    else:
        monkeypatch.setenv("TGSELL_SERVER_OPENS_VAULT", opens)
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()
    ensure_schema()


@pytest.fixture
def server(monkeypatch):
    """The copy on a server, as every server is unless it says otherwise: the switch absent."""
    _be_a_server(monkeypatch, opens=None)


@pytest.fixture
def opening(monkeypatch):
    """The copy on a server that opens its own vault: ``TGSELL_SERVER_OPENS_VAULT=true``."""
    _be_a_server(monkeypatch, opens="true")


def _browser(address: str = STRANGER) -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = address
    return client


def _on_the_form(client: TestClient, fake, email: str, password: str) -> httpx.Response:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": fake.code(email)},
        headers=HEADERS,
    )


def _in_then_out(fake, email: str = OWNER, password: str = PASSWORD) -> None:
    """Somebody signs in on the form and out again: the vault was open, and is shut now."""
    client = _browser(ELSEWHERE)
    assert _on_the_form(client, fake, email, password).json()["authenticated"] is True
    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    assert secret_box.unlocked is False


def _hand_off(client: TestClient, fake, email: str) -> str | None:
    """The whole round from the website; where it ended (``None`` is the app itself)."""
    sent = client.get(START, follow_redirects=False)
    asked = parse_qs(urlsplit(sent.headers["location"]).query)
    state, challenge = asked["state"][0], asked["code_challenge"][0]
    back = client.get(
        BACK,
        params={"state": state, "code": fake.hand_off(email, challenge)},
        follow_redirects=False,
    )
    assert back.status_code == 303, back.text
    return parse_qs(urlsplit(back.headers["location"]).query).get("signin", [None])[0]


def _the_copy() -> dict | None:
    with session_scope() as session:
        row = session.get(SettingRow, COPY)
        return dict(row.value) if row is not None else None


def _audits(action: str) -> list[AuditEvent]:
    with session_scope() as session:
        found = session.scalars(
            select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
        ).all()
        for row in found:
            session.expunge(row)
        return list(found)


# ------------------------------------------------------------------ off unless set


def test_it_is_off_unless_it_is_set(server, fake) -> None:
    """Absent, the switch is off: a sign-in opens the vault as it always has, and no copy is
    written for the server to open it with."""
    assert get_settings().server_opens_vault is False
    client = _browser()

    assert _on_the_form(client, fake, OWNER, PASSWORD).json()["authenticated"] is True

    assert _the_copy() is None
    assert _audits("vault.server_copy_written") == []


def test_off_a_shut_vault_still_waits_for_the_form(server, fake) -> None:
    _in_then_out(fake)

    assert _hand_off(_browser(), fake, OWNER) == "vault_shut"
    assert secret_box.unlocked is False


def test_a_pc_refuses_it(monkeypatch) -> None:
    """A PC has no server pepper and nobody it should open its vault for by itself: the
    setting there would be half of something, so the app does not start with it."""
    monkeypatch.setenv("TGSELL_SERVER_OPENS_VAULT", "true")
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="TGSELL_SERVER_OPENS_VAULT"):
        get_settings()


# ------------------------------------------------------------------ on


def test_on_a_copy_is_written_once_the_vault_is_open(opening, fake) -> None:
    first = _browser()
    assert _on_the_form(first, fake, OWNER, PASSWORD).json()["authenticated"] is True

    copy = _the_copy()
    assert copy is not None
    assert len(_audits("vault.server_copy_written")) == 1
    # It holds no key in the clear: nothing in it is the vault's key, in any spelling.
    dek = secret_box.key_to_wrap()
    import base64

    for spelling in (
        dek.hex(),
        base64.b64encode(dek).decode(),
        base64.urlsafe_b64encode(dek).decode(),
    ):
        assert spelling not in str(copy)

    # A second sign-in finds it current and writes nothing.
    second = _browser(ELSEWHERE)
    assert _on_the_form(second, fake, OWNER, PASSWORD).json()["authenticated"] is True
    assert len(_audits("vault.server_copy_written")) == 1
    assert _the_copy() == copy


def test_on_a_shut_vault_opens_for_a_vouched_person_on_the_form(opening, fake) -> None:
    """Somebody with no copy of their own — new here — signs in on the form over a shut vault.
    Without the switch they would meet the vault step; with it the server opens the vault for
    them, says so, and their own copy is made while their password is in hand."""
    _in_then_out(fake)
    client = _browser()

    answer = _on_the_form(client, fake, MEMBER, THEIRS)

    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    assert answer.json()["vault_required"] is False
    assert secret_box.unlocked is True
    (opened,) = [
        a for a in _audits("vault.unlocked") if (a.after or {}).get("with") == "server_copy"
    ]
    assert opened.actor == "server"
    assert opened.after["for"] == "member"
    with session_scope() as session:
        member = session.scalar(select(User).where(User.email_key == MEMBER))
        assert vault_keys.is_current(session, member)


def test_on_a_shut_vault_opens_for_a_vouched_person_from_the_website(opening, fake) -> None:
    """The hand-off brings no password; with the switch on it does not need one."""
    _in_then_out(fake)
    client = _browser()

    assert _hand_off(client, fake, OWNER) is None

    assert secret_box.unlocked is True
    assert client.get(SESSION).json()["authenticated"] is True
    (opened,) = [
        a for a in _audits("vault.unlocked") if (a.after or {}).get("with") == "server_copy"
    ]
    assert opened.after["for"] == "owner"


def test_on_somebody_new_from_the_website_is_made_over_a_shut_vault(opening, fake) -> None:
    _in_then_out(fake)
    client = _browser()

    assert _hand_off(client, fake, NEWCOMER) is None

    assert client.get(SESSION).json()["user"]["email"] == NEWCOMER
    assert secret_box.unlocked is True


def test_on_a_stranger_or_a_refused_person_opens_nothing(opening, fake) -> None:
    """The copy opens the vault for somebody the sign-in server has *just* vouched for, and
    this installation has let in. A way back with no hand-off behind it, an exchange the
    sign-in server refused, a wrong password, a person switched off here: the vault stays
    shut for each."""
    _in_then_out(fake)
    _in_then_out(fake, MEMBER, THEIRS)  # new here, so the server opened it for them: fine
    with session_scope() as session:
        session.scalar(select(User).where(User.email_key == MEMBER)).active = False

    def opened_by_the_server() -> int:
        return len(
            [a for a in _audits("vault.unlocked") if (a.after or {}).get("with") == "server_copy"]
        )

    before = opened_by_the_server()
    stray = _browser().get(
        BACK, params={"state": "s" * 43, "code": "c" * 43}, follow_redirects=False
    )
    assert secret_box.unlocked is False
    assert "signin=expired" in stray.headers["location"]

    fake.members[OWNER].suspended = True
    assert _hand_off(_browser(), fake, OWNER) == "suspended"
    assert secret_box.unlocked is False
    fake.members[OWNER].suspended = False

    wrong = _browser().post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": "not-the-password", "code": fake.code(OWNER)},
        headers=HEADERS,
    )
    assert wrong.status_code == 401
    assert secret_box.unlocked is False

    assert _hand_off(_browser(), fake, MEMBER) == "switched_off"
    assert secret_box.unlocked is False
    on_the_form = _on_the_form(_browser(), fake, MEMBER, THEIRS)
    assert on_the_form.status_code == 401
    assert secret_box.unlocked is False

    assert opened_by_the_server() == before


def test_the_copy_is_useless_with_another_pepper(opening, fake, monkeypatch) -> None:
    """The copy is wrapped under the server's pepper and nothing in the data folder. The data
    folder carried to a server with another pepper — or the pepper changed — opens nothing
    with it; the next person to open the vault the ordinary way has it written again."""
    _in_then_out(fake)
    old = _the_copy()
    assert old is not None

    _be_a_server(monkeypatch, opens="true", pepper=ANOTHER_PEPPER)

    assert secrets_mod.open_for_the_server(old) is None
    assert _hand_off(_browser(), fake, OWNER) == "vault_shut"
    assert secret_box.unlocked is False


# ------------------------------------------------------------------ off again


def test_switched_off_again_the_copy_is_gone_at_start(opening, fake, monkeypatch) -> None:
    """Off is not only *write no copy*: a copy left from when it was on is removed when the
    app starts, so turning it off takes away what it gave."""
    _in_then_out(fake)
    assert _the_copy() is not None

    _be_a_server(monkeypatch, opens=None)
    with TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000)):
        pass  # the app starting, and stopping again

    assert _the_copy() is None
    assert len(_audits("vault.server_copy_removed")) == 1
