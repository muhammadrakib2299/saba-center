"""A new recovery key for a vault that stays (**D127**).

The recovery key is the vault's passphrase: shown once, to whoever makes the vault, and the one
thing that opens it when no password can. It is lost like anything shown once — and on
2026-11-18 one was typed into a chat, and another was never written down by the person it was
shown to. Until now the only remedy was a new vault (`scripts/rekey_vault.py`, for a key that
is gone *and* a vault nobody can open).

So an owner, signed in and with their own password in the request, can have a new one made:
the vault's key is wrapped under it in place of the old recovery key, and nothing else moves —
not the key itself, not anybody's copy of it. The refusals come first here too: this hands a
secret back, and every one of them is a way to it if it is wrong.
"""

from __future__ import annotations

import re

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.domain.errors import LockedError
from app.server.domain.states import UserRole
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, LoginEvent, SettingRow, User
from app.server.infra.secrets import SETTINGS_KEY, secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
KEY = "/api/v1/auth/vault/recovery-key"
OWNER = "owner@example.test"
MEMBER = "member@example.test"
NEWCOMER = "newcomer@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "a-members-passw0rd"
PIN = "24680"

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"

SHAPE = re.compile(r"(?:[A-Z2-9]{5}-){5}[A-Z2-9]{5}")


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
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


def _restart() -> None:
    """Every session gone and the vault shut, as after the process starts again."""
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


def _the_owner(fake, browser: TestClient | None = None) -> tuple[TestClient, str]:
    """The first person here, signed in — and the recovery key their sign-in was shown."""
    browser = browser or _browser()
    answer = _sign_in(browser, fake, OWNER, PASSWORD)
    assert answer.status_code == 200, answer.text
    shown = answer.json()["recovery_key"]
    assert SHAPE.fullmatch(shown)
    return browser, shown


def _a_member(fake, email: str = MEMBER) -> TestClient:
    """A second person, in while the vault is open: a member, with a copy of their own."""
    browser = _browser()
    answer = _sign_in(browser, fake, email, THEIRS)
    assert answer.json()["authenticated"] is True, answer.text
    return browser


def _the_vaults_row() -> dict:
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        assert row is not None
        return dict(row.value)


def _opens(secret: str) -> bool:
    """Whether ``secret`` opens the shut vault, the way the command line asks."""
    secret_box.lock()
    auth.reset_for_tests()
    with session_scope() as session:
        try:
            auth.unlock_with_any(session, secret)
        except LockedError:
            return False
    return secret_box.unlocked


def _ask(browser: TestClient, password: str | None = PASSWORD, **kwargs: object) -> httpx.Response:
    body = {} if password is None else {"password": password}
    return browser.post(KEY, json=body, headers=kwargs.pop("headers", HEADERS), **kwargs)  # type: ignore[arg-type]


# ------------------------------------------------------------------ what must not work


def test_nobody_who_is_not_signed_in_is_given_one(fake) -> None:
    _the_owner(fake)
    before = _the_vaults_row()

    answer = _ask(_browser())

    assert answer.status_code == 401
    assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


def test_it_takes_the_persons_own_password_in_the_request(fake) -> None:
    """A session found unattended must not be able to mint the key that opens the vault: the
    rule the screen-lock PIN and the second factor already have."""
    browser, _ = _the_owner(fake)
    before = _the_vaults_row()

    wrong = _ask(browser, "not-the-password")
    without = _ask(browser, None)
    no_origin = _ask(browser, headers={})

    assert (wrong.status_code, wrong.json()["code"]) == (401, "auth.invalid_credentials")
    assert without.status_code == 422
    assert (no_origin.status_code, no_origin.json()["code"]) == (403, "request.csrf")
    for answer in (wrong, without, no_origin):
        assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


@pytest.mark.parametrize("role", [UserRole.MEMBER, UserRole.ADMIN])
def test_only_an_owner_is_given_one(fake, role: UserRole) -> None:
    """The recovery key opens everything every person's password does. An admin locks the
    vault and manages people; what replaces its last key is the owner's."""
    _the_owner(fake)
    member = _a_member(fake)
    with session_scope() as session:
        row = session.scalar(select(User).where(User.email_key == MEMBER))
        row.role = role.value
    before = _the_vaults_row()

    answer = member.post(KEY, json={"password": THEIRS}, headers=HEADERS)

    assert (answer.status_code, answer.json()["code"]) == (403, "auth.forbidden")
    assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


def test_a_locked_screen_is_given_nothing(fake) -> None:
    browser, _ = _the_owner(fake)
    pinned = browser.put(
        "/api/v1/auth/screen/pin", json={"password": PASSWORD, "pin": PIN}, headers=HEADERS
    )
    assert pinned.status_code == 200, pinned.text
    assert browser.post("/api/v1/auth/screen/lock", headers=HEADERS).status_code == 200
    before = _the_vaults_row()

    answer = _ask(browser)

    assert (answer.status_code, answer.json()["code"]) == (403, "auth.screen_locked")
    assert _the_vaults_row() == before


def test_a_shut_vault_has_no_key_to_wrap_again(fake) -> None:
    """The vault's key is wrapped under the new recovery key from memory. With the vault shut
    there is nothing in memory, and no session should be standing either — but if one is, it
    is told so rather than handed a key that opens nothing."""
    browser, _ = _the_owner(fake)
    before = _the_vaults_row()
    secret_box.lock()

    answer = _ask(browser)

    assert (answer.status_code, answer.json()["code"]) == (401, "auth.vault_locked")
    assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


def test_an_installation_opened_from_its_environment_is_not_given_one(fake, monkeypatch) -> None:
    """A developer's convenience: `TGSELL_PASSPHRASE` opens the vault at every start. With a
    new recovery key that passphrase opens nothing, and the next start would stop on it."""
    browser, _ = _the_owner(fake)
    before = _the_vaults_row()
    monkeypatch.setenv("TGSELL_PASSPHRASE", "a-developers-own-passphrase")
    get_settings.cache_clear()

    answer = _ask(browser)

    assert (answer.status_code, answer.json()["code"]) == (409, "resource.conflict")
    assert "TGSELL_PASSPHRASE" in answer.json()["detail"]
    assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


def test_a_program_is_not_given_one(fake) -> None:
    """A key is a string in somebody else's configuration file. What this route hands back
    would be in that file's hands afterwards."""
    from app.server.services import api_keys

    _the_owner(fake)
    with session_scope() as session:
        token = api_keys.mint(session, name="a program", scopes=["settings.manage"]).token
    before = _the_vaults_row()

    answer = _browser().post(KEY, json={"password": PASSWORD}, headers={"x-api-key": token})

    assert answer.status_code == 403, answer.text
    assert "recovery_key" not in answer.text
    assert _the_vaults_row() == before


def test_on_a_server_it_is_behind_the_sign_in_like_everything_else(server, fake) -> None:
    """**D125**. A stranger at the public address, and a key presented from there: neither is
    a person signed in, and a key from another device delivers accounts and does nothing else."""
    from app.server.services import api_keys

    _the_owner(fake, _through_the_proxy())
    with session_scope() as session:
        token = api_keys.mint(session, name="a program", scopes=["settings.manage"]).token
    before = _the_vaults_row()

    stranger = _through_the_proxy().post(KEY, json={"password": PASSWORD}, headers=HEADERS)
    with_a_key = _through_the_proxy().post(
        KEY, json={"password": PASSWORD}, headers={"x-api-key": token}
    )

    assert stranger.status_code == 401
    assert (with_a_key.status_code, with_a_key.json()["code"]) == (401, "auth.api_key")
    assert _the_vaults_row() == before


# ------------------------------------------------------------------ what it does


def test_an_owner_is_given_a_new_one_once_and_the_old_one_opens_nothing(fake) -> None:
    browser, old = _the_owner(fake)

    answer = _ask(browser)

    assert answer.status_code == 200, answer.text
    new = answer.json()["recovery_key"]
    assert SHAPE.fullmatch(new)
    assert new != old
    # Shown once: in this answer, which nothing between here and the screen may keep.
    assert answer.headers["cache-control"] == "no-store"
    assert _opens(old) is False
    assert _opens(new) is True


def test_on_a_server_too(server, fake) -> None:
    browser, old = _the_owner(fake, _through_the_proxy())

    answer = _ask(browser)

    assert answer.status_code == 200, answer.text
    assert _opens(old) is False
    assert _opens(answer.json()["recovery_key"]) is True


def test_the_vaults_own_key_is_the_one_it_was(fake) -> None:
    """Only what wraps it changed. Everything sealed before is read after — which is the
    whole difference from a re-key, where the key itself is new and nothing old is."""
    browser, _ = _the_owner(fake)
    sealed = secret_box.encrypt("kept before", table="a_table", column="a_column", row=7)

    new = _ask(browser).json()["recovery_key"]

    assert _opens(new) is True
    assert secret_box.decrypt(sealed, table="a_table", column="a_column", row=7) == b"kept before"


def test_everybodys_own_password_still_opens_it(fake) -> None:
    browser, _ = _the_owner(fake)
    _a_member(fake)
    people_before = _the_vaults_row()["people"]
    assert len(people_before) == 2

    assert _ask(browser).status_code == 200

    row = _the_vaults_row()
    assert row["people"] == people_before
    for email, password in ((OWNER, PASSWORD), (MEMBER, THEIRS)):
        _restart()
        again = _sign_in(_browser(), fake, email, password).json()
        assert (again["authenticated"], again["vault_required"]) == (True, False), email


def test_both_halves_of_the_old_key_are_gone_from_the_row(fake) -> None:
    """The vault's passphrase wraps its key twice: with this machine's pepper, and without it
    for a backup opened elsewhere. A new key that replaced one half would leave the old key
    opening the other."""
    browser, _ = _the_owner(fake)
    before = _the_vaults_row()

    assert _ask(browser).status_code == 200

    after = _the_vaults_row()
    for part in ("salt", "nonce", "ciphertext"):
        assert after[part] != before[part], part
        assert after["recovery"][part] != before["recovery"][part], part
    assert after["kdf"] == before["kdf"]


def test_the_vault_step_takes_the_new_key_and_refuses_the_old_one(fake) -> None:
    """Where a person meets it: stopped at the vault step with no copy of their own."""
    browser, old = _the_owner(fake)
    new = _ask(browser).json()["recovery_key"]
    _restart()
    newcomer = _browser()
    stopped = _sign_in(newcomer, fake, NEWCOMER, THEIRS).json()
    assert stopped["vault_required"] is True

    refused = newcomer.post("/api/v1/auth/vault", json={"passphrase": old}, headers=HEADERS)
    opened = newcomer.post("/api/v1/auth/vault", json={"passphrase": new}, headers=HEADERS)

    assert (refused.status_code, refused.json()["code"]) == (401, "auth.locked")
    assert opened.status_code == 200, opened.text
    assert opened.json()["authenticated"] is True


def test_the_words_name_the_recovery_key_and_the_vault_step_names_both_answers(fake) -> None:
    """One name for the secret (the vault review's A7). The first run hands over a *recovery
    key*; the refusals said *vault key*. The vault step's field asks for the recovery key or the
    password the person had before, and a wrong answer named only a key, by the old name, also to
    somebody who had typed their old password."""
    browser, _ = _the_owner(fake)
    wrong = _ask(browser, "not-the-password")
    _restart()
    newcomer = _browser()
    assert _sign_in(newcomer, fake, NEWCOMER, THEIRS).json()["vault_required"] is True

    refused = newcomer.post("/api/v1/auth/vault", json={"passphrase": THEIRS}, headers=HEADERS)

    # A wrong password is counted, and says how many tries are left (A10).
    assert wrong.json()["detail"].startswith("That password did not match.")
    assert (refused.status_code, refused.json()["code"]) == (401, "auth.locked")
    assert refused.json()["detail"] == auth.NOT_THE_KEY
    assert refused.json()["detail"].startswith(
        "That is not the recovery key, or the password you had before."
    )
    for answer in (wrong, refused):
        assert "vault key" not in answer.text.lower()


def test_the_vault_step_still_says_when_it_has_had_too_many(fake) -> None:
    """Its own sentence for a wrong answer, and the limit's own once the limit is reached."""
    _the_owner(fake)
    _restart()
    newcomer = _browser()
    assert _sign_in(newcomer, fake, NEWCOMER, THEIRS).json()["vault_required"] is True

    answers = [
        newcomer.post("/api/v1/auth/vault", json={"passphrase": f"wrong-{n}-xx"}, headers=HEADERS)
        for n in range(auth.MAX_FAILED_UNLOCKS + 1)
    ]

    assert [a.json()["detail"] for a in answers[:-1]] == [
        auth.NOT_THE_KEY
    ] * auth.MAX_FAILED_UNLOCKS
    assert answers[-1].json()["detail"] == "Too many failed attempts. Restart the app to try again."


def test_each_one_made_replaces_the_one_before(fake) -> None:
    browser, old = _the_owner(fake)

    first = _ask(browser).json()["recovery_key"]
    second = _ask(browser).json()["recovery_key"]

    assert len({old, first, second}) == 3
    assert (_opens(old), _opens(first), _opens(second)) == (False, False, True)


# ------------------------------------------------------------------ what is written down


def test_it_is_written_down_that_it_was_done_and_never_the_key(fake, capsys) -> None:
    browser, old = _the_owner(fake)
    capsys.readouterr()

    new = _ask(browser).json()["recovery_key"]

    with session_scope() as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "vault.recovery_key_replaced")
        ).all()
        assert len(events) == 1
        (event,) = events
        owner = session.scalar(select(User).where(User.email_key == OWNER))
        assert event.actor == owner.username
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
        assert new not in kept
        assert new.replace("-", "") not in kept
        assert old not in kept
