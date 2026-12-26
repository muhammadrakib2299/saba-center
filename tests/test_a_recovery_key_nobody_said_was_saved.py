"""A recovery key nobody has said is saved is asked about again (**D244**).

The installed app's first run, photographed by the owner on 2026-11-25: the first sign-in makes
the vault and *Save your recovery key* holds the key on screen until *I saved it somewhere
safe* is ticked. The key lived in that screen's memory and nowhere else (D112). A window
closed with *Exit*, a Ctrl+R, a renderer or a backend that died took it, after the vault
already existed; the next start went on to the PIN and the app, and nothing ever mentioned the
key again. An owner then had a vault whose recovery key nobody held, and did not know it.

The key is still kept nowhere: what the server keeps is that nobody has said it is saved. The
first sign-in and a new key (D127) write that down; an owner's *I saved it* takes it away
(`POST /auth/vault/recovery-key/saved`); and while it stands, the session tells an owner when
that key was made, so the gate can ask. Nobody else is told, and nobody else may say so.
"""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, SettingRow
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
SAVED = "/api/v1/auth/vault/recovery-key/saved"
NEW_KEY = "/api/v1/auth/vault/recovery-key"
OWNER = "owner@example.test"
MEMBER = "member@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "a-members-passw0rd"
PIN = "24680"

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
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
    return center_gateway


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _restart() -> None:
    """Every session gone and the vault shut, as after the app is closed and opened again."""
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _browser() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _through_the_proxy() -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    return client


def _sign_in(client: TestClient, fake, email: str, password: str) -> httpx.Response:
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": fake.code(email)},
        headers=HEADERS,
    )


def _the_first_sign_in(fake, browser: TestClient | None = None) -> tuple[TestClient, dict]:
    """The first person here, signed in: their sign-in made the vault and was shown its key."""
    browser = browser or _browser()
    answer = _sign_in(browser, fake, OWNER, PASSWORD)
    assert answer.status_code == 200, answer.text
    assert answer.json()["recovery_key"]
    return browser, answer.json()


def _unsaved(browser: TestClient) -> str | None:
    state = browser.get("/api/v1/auth/session")
    assert state.status_code == 200, state.text
    return state.json()["recovery_key_unsaved"]


def _say_saved(browser: TestClient, made_at: str | None = None, **kwargs: object) -> httpx.Response:
    """*I saved it*, said of the key made at ``made_at``: by default the one the session asks
    about, as the gate and the card send it."""
    if made_at is None:
        made_at = _unsaved(browser) or "2026-01-01T00:00:00.000Z"
    return browser.post(
        SAVED,
        json={"made_at": made_at},
        headers=kwargs.pop("headers", HEADERS),  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


def _the_record() -> dict | None:
    with session_scope() as session:
        row = session.get(SettingRow, auth.UNSAVED_KEY)
        return None if row is None else dict(row.value)


def _said_saved() -> int:
    with session_scope() as session:
        return len(
            session.scalars(
                select(AuditEvent).where(AuditEvent.action == "vault.recovery_key_saved")
            ).all()
        )


# ------------------------------------------------------------------ what is kept and told


def test_the_first_sign_in_leaves_its_key_unsaved_until_the_owner_says_so(fake) -> None:
    browser, made = _the_first_sign_in(fake)

    # The answer that showed the key says so too, so the screen does not have to ask.
    assert made["recovery_key_unsaved"] is not None
    assert _unsaved(browser) == made["recovery_key_unsaved"]

    said = _say_saved(browser)

    assert said.status_code == 200, said.text
    # The answer is the session, with nothing left to ask about: the gate draws its next face.
    assert said.json()["authenticated"] is True
    assert said.json()["recovery_key_unsaved"] is None
    assert _unsaved(browser) is None
    assert _the_record() is None


def test_a_window_closed_on_the_key_is_asked_about_at_the_next_sign_in(fake) -> None:
    """The window closed, reloaded or crashed before *Continue*: the key went with it. The next
    sign-in is not shown that key again, and is told it was never said saved, and since when."""
    _, made = _the_first_sign_in(fake)
    _restart()

    again = _sign_in(_browser(), fake, OWNER, PASSWORD)

    assert again.status_code == 200, again.text
    assert again.json().get("recovery_key") is None
    assert again.json()["recovery_key_unsaved"] == made["recovery_key_unsaved"]
    made_at = datetime.fromisoformat(made["recovery_key_unsaved"])
    assert made_at.tzinfo is not None


def test_a_reload_on_the_same_session_is_asked_about_too(fake) -> None:
    """Ctrl+R, or a page that crashed: the session is still there, and so is the question."""
    browser, made = _the_first_sign_in(fake)

    assert _unsaved(browser) == made["recovery_key_unsaved"]
    assert _unsaved(browser) == made["recovery_key_unsaved"]


def test_a_new_key_is_unsaved_until_it_is_said_saved(fake) -> None:
    """D127's new key is shown once too, in a dialog that can close or crash before *I have
    saved it*, after the key before it stopped opening the vault."""
    browser, made = _the_first_sign_in(fake)
    assert _say_saved(browser).status_code == 200

    answer = browser.post(NEW_KEY, json={"password": PASSWORD}, headers=HEADERS)

    assert answer.status_code == 200, answer.text
    unsaved = _unsaved(browser)
    assert unsaved is not None
    assert datetime.fromisoformat(unsaved) >= datetime.fromisoformat(made["recovery_key_unsaved"])
    assert _say_saved(browser).status_code == 200
    assert _unsaved(browser) is None


def test_a_new_key_made_before_the_first_was_said_saved_moves_the_moment_on(fake) -> None:
    browser, made = _the_first_sign_in(fake)

    assert browser.post(NEW_KEY, json={"password": PASSWORD}, headers=HEADERS).status_code == 200

    assert _unsaved(browser) is not None
    assert datetime.fromisoformat(_unsaved(browser)) >= datetime.fromisoformat(
        made["recovery_key_unsaved"]
    )


def test_saying_so_twice_is_said_once(fake) -> None:
    browser, _ = _the_first_sign_in(fake)

    first = _say_saved(browser)
    second = _say_saved(browser)

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json()["recovery_key_unsaved"] is None
    assert _said_saved() == 1


def test_the_record_holds_no_key_and_the_saying_is_written_down(fake) -> None:
    """The key is kept nowhere (D112): the record is the moment it was made, and nothing more."""
    browser, made = _the_first_sign_in(fake)
    key = made["recovery_key"]

    record = _the_record()

    assert record is not None
    assert set(record) == {"made_at"}
    assert key not in str(record)
    assert key.replace("-", "") not in str(record)

    assert _say_saved(browser).status_code == 200

    with session_scope() as session:
        (event,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "vault.recovery_key_saved")
        ).all()
        assert event.actor and event.actor != "system"
        assert key not in f"{event.after} {event.before} {event.note}"


# ------------------------------------------------------------------ who is told, who may say


def test_only_an_owner_is_told_or_may_say_so(fake) -> None:
    """Only an owner can make a new key (D127), so only an owner is asked about this one."""
    _the_first_sign_in(fake)
    member = _browser()
    signed_in = _sign_in(member, fake, MEMBER, THEIRS)
    assert signed_in.json()["authenticated"] is True, signed_in.text

    assert signed_in.json()["recovery_key_unsaved"] is None
    assert _unsaved(member) is None
    refused = _say_saved(member)

    assert (refused.status_code, refused.json()["code"]) == (403, "auth.forbidden")
    assert _the_record() is not None


def test_nobody_signed_in_is_told_or_may_say_so(fake) -> None:
    _the_first_sign_in(fake)
    stranger = _browser()

    assert stranger.get("/api/v1/auth/session").json()["recovery_key_unsaved"] is None
    assert _say_saved(stranger).status_code == 401
    assert _the_record() is not None


def test_a_request_without_its_origin_header_is_refused(fake) -> None:
    browser, _ = _the_first_sign_in(fake)

    refused = _say_saved(browser, headers={})

    assert (refused.status_code, refused.json()["code"]) == (403, "request.csrf")
    assert _the_record() is not None


def test_a_program_may_not_say_so(fake) -> None:
    """A key is somebody else's file, not the person who was shown the key."""
    from app.server.services import api_keys

    _the_first_sign_in(fake)
    with session_scope() as session:
        token = api_keys.mint(session, name="a program", scopes=["settings.manage"]).token

    refused = _browser().post(
        SAVED, json={"made_at": _the_record()["made_at"]}, headers={**HEADERS, "x-api-key": token}
    )

    assert refused.status_code == 403, refused.text
    assert _the_record() is not None


def test_a_locked_screen_may_not_say_so(fake) -> None:
    browser, _ = _the_first_sign_in(fake)
    pinned = browser.put(
        "/api/v1/auth/screen/pin", json={"password": PASSWORD, "pin": PIN}, headers=HEADERS
    )
    assert pinned.status_code == 200, pinned.text
    assert browser.post("/api/v1/auth/screen/lock", headers=HEADERS).status_code == 200

    refused = _say_saved(browser)

    assert (refused.status_code, refused.json()["code"]) == (403, "auth.screen_locked")
    assert _the_record() is not None


def test_on_a_server_too(server, fake) -> None:
    """The copy on a server makes its vault at its first sign-in on the form, as a PC does."""
    browser, made = _the_first_sign_in(fake, _through_the_proxy())

    assert made["recovery_key_unsaved"] is not None
    assert _say_saved(browser).status_code == 200
    assert _unsaved(browser) is None


def test_an_installation_from_before_is_asked_nothing(fake) -> None:
    """A vault made before this has no record: nobody can know now whether its key was saved,
    and asking every owner about a key they may well have would be a false alarm."""
    browser, _ = _the_first_sign_in(fake)
    with session_scope() as session:
        session.delete(session.get(SettingRow, auth.UNSAVED_KEY))

    assert _unsaved(browser) is None


# ------------------------------------------------------------- said of one key, the one shown


def test_the_answer_that_carries_a_key_says_when_it_was_made(fake) -> None:
    """What the screen showing it sends back, and what its file and printout say."""
    browser, made = _the_first_sign_in(fake)

    assert made["recovery_key_made_at"] == made["recovery_key_unsaved"]
    again = browser.post(NEW_KEY, json={"password": PASSWORD}, headers=HEADERS)
    assert again.status_code == 200, again.text
    assert again.json()["made_at"] == _unsaved(browser)
    assert datetime.fromisoformat(again.json()["made_at"]) >= datetime.fromisoformat(
        made["recovery_key_made_at"]
    )


def test_a_key_shown_before_a_newer_one_was_made_does_not_mark_the_newer_one_saved(fake) -> None:
    """Session A is shown the first key. Session B, the same owner, makes a new one and closes
    its dialog. A's *Continue* used to take the question away: a vault whose live key nobody
    holds, and nothing asking again."""
    first, made = _the_first_sign_in(fake)
    second = _browser()
    assert _sign_in(second, fake, OWNER, PASSWORD).json()["authenticated"] is True
    newer = second.post(NEW_KEY, json={"password": PASSWORD}, headers=HEADERS)
    assert newer.status_code == 200, newer.text

    refused = _say_saved(first, made["recovery_key_made_at"])

    assert (refused.status_code, refused.json()["code"]) == (409, auth.KEY_REPLACED)
    assert "newer recovery key" in refused.json()["detail"]
    assert _unsaved(first) == newer.json()["made_at"], "the newer key is still asked about"
    assert _said_saved() == 0
    # Said of the newer key, it is saved.
    assert _say_saved(second, newer.json()["made_at"]).status_code == 200
    assert _unsaved(first) is None


def test_saying_so_names_the_key(fake) -> None:
    """Without the moment there is no key to say it of."""
    browser, _ = _the_first_sign_in(fake)

    refused = browser.post(SAVED, headers=HEADERS)

    assert refused.status_code == 422, refused.text
    assert _the_record() is not None


def test_the_same_moment_written_another_way_is_the_same_key(fake) -> None:
    browser, made = _the_first_sign_in(fake)
    moment = datetime.fromisoformat(made["recovery_key_made_at"])

    said = _say_saved(browser, moment.isoformat())

    assert said.status_code == 200, said.text
    assert _unsaved(browser) is None


def test_a_key_that_has_just_opened_the_vault_is_not_asked_about(fake) -> None:
    """Whoever types the recovery key has it. The next screen told them it was *not marked saved,
    and is not shown again*, and offered to make another in its place."""
    _, made = _the_first_sign_in(fake)
    fake.member(OWNER, "Another-Passw0rd1", display_name="Pat Owner")
    _restart()
    browser = _browser()
    waiting = _sign_in(browser, fake, OWNER, "Another-Passw0rd1")
    assert waiting.json()["vault_required"], waiting.text

    wrong = browser.post("/api/v1/auth/vault", json={"passphrase": "not-it"}, headers=HEADERS)
    assert wrong.status_code != 200
    assert _the_record() is not None

    opened = browser.post(
        "/api/v1/auth/vault", json={"passphrase": made["recovery_key"]}, headers=HEADERS
    )

    assert opened.status_code == 200, opened.text
    assert opened.json()["recovery_key_unsaved"] is None
    assert _the_record() is None
    assert _said_saved() == 1, "and it is on the audit trail"


def test_a_key_made_while_the_older_one_was_being_typed_is_still_asked_about(
    fake, monkeypatch
) -> None:
    """Checking a key takes a moment. A new one made in another window in that moment is a key
    nobody has said is saved, and the older one typed here said so for it (the security audit of
    2026-12-26)."""
    browser, made = _the_first_sign_in(fake)
    assert _unsaved(browser) is not None
    fake.member(OWNER, "another-passw0rd", display_name="Pat Owner")
    _restart()
    browser = _browser()
    waiting = _sign_in(browser, fake, OWNER, "another-passw0rd")
    assert waiting.json()["vault_required"] is True

    opens = auth._open_vault
    newer: list[str] = []

    def opened_while_another_window_makes_a_key(session, passphrase):
        with session_scope() as another_window:
            newer.append(auth._unsaved_from_now(another_window).isoformat())
        opens(session, passphrase)

    monkeypatch.setattr(auth, "_open_vault", opened_while_another_window_makes_a_key)
    answer = browser.post(
        "/api/v1/auth/vault", json={"passphrase": made["recovery_key"]}, headers=HEADERS
    )
    assert answer.status_code == 200, answer.text
    assert newer and _the_record() is not None, "the newer key was marked saved"


def test_the_password_from_before_says_nothing_about_the_key(fake) -> None:
    _the_first_sign_in(fake)
    fake.member(OWNER, "Another-Passw0rd1", display_name="Pat Owner")
    _restart()
    browser = _browser()
    _sign_in(browser, fake, OWNER, "Another-Passw0rd1")

    opened = browser.post("/api/v1/auth/vault", json={"passphrase": PASSWORD}, headers=HEADERS)

    assert opened.status_code == 200, opened.text
    assert opened.json()["recovery_key_unsaved"] is not None
