"""The person's own password opens the vault — there is no vault key to type (D112).

The operator, 2026-11-12, asked for the app to open on an email and a password, and chose,
when asked what becomes of the vault key: *each person's login password unlocks the vault,
and a backup is restored with the owner's password.*

Until then two secrets stood between a person and the app after every start: their password,
which says who they are, and the vault key, which opens the encrypted store and was typed on a
screen of its own (§216). Now:

* the vault's key is kept once per person, under their own password and this PC's keyring
  secret, so a sign-in opens the vault with the password alone;
* an owner's copy is also kept under the password alone, so a backup opens on a new PC with
  it;
* a new installation is made with no vault key to choose. The app makes one — the *recovery
  key* — shows it once, and it is asked for only when no password can open the vault: a
  forgotten password, or one changed somewhere that could not re-wrap the key;
* an installation made before this keeps its vault key as its recovery key, asks for it at
  one more sign-in, and from then on the password is enough.

Since **D115** the password is the person's Saba MoBeLa password, checked by Saba Center with
their authenticator code; these tests sign in through a fake of it (``tests/fake_center.py``).
A password changed there, where this PC cannot see it happen, leaves the person's copy behind:
the recovery key — or the password they had before — opens the vault once, and the copy is made
again under the new one.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import reset_engine, session_scope
from app.server.infra.models import SettingRow, User
from app.server.infra.secrets import SETTINGS_KEY, secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, backup, users

HEADERS = {"X-Requested-With": "tg-sell"}
PASSWORD = "Passw0rd-Test1"
OWNER = {"email": "owner@example.test", "password": PASSWORD, "pin": "24680"}
OPERATOR = {"email": "operator@example.test", "password": "0perator-password"}
RECOVERY_KEY = re.compile(r"^[A-Z2-9]{5}(-[A-Z2-9]{5}){5}$")


@pytest.fixture(autouse=True)
def _gateway(center_gateway):
    """Saba Center, with the owner and an operator switched on for TG Sell."""
    center_gateway.member(OWNER["email"], PASSWORD, display_name="Pat Owner")
    center_gateway.member(OPERATOR["email"], OPERATOR["password"])
    global _center
    _center = center_gateway
    return center_gateway


_center = None


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _restart() -> None:
    """The app stopped and started: the key is gone from memory, and every session with it."""
    secret_box.lock()
    auth.reset_for_tests()


def _sign_in(client: TestClient, email: str, password: str):
    """Email, password and a fresh code from the person's authenticator (D115)."""
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": _center.code(email)},
        headers=HEADERS,
    )


def _new_installation(client: TestClient) -> dict:
    """The first sign-in on a new PC: it makes the vault, and the owner chooses a PIN."""
    made = _sign_in(client, OWNER["email"], PASSWORD)
    assert made.status_code == 200, made.text
    pinned = client.put(
        "/api/v1/auth/screen/pin",
        json={"pin": OWNER["pin"], "password": PASSWORD},
        headers=HEADERS,
    )
    assert pinned.status_code == 200, pinned.text
    return made.json()


def _stored_key() -> dict:
    with session_scope() as session:
        return dict(session.get(SettingRow, SETTINGS_KEY).value)


def _user(identifier: str) -> User:
    with session_scope() as session:
        user = users.find_by_identifier(session, identifier)
        session.expunge(user)
        return user


# ------------------------------------------------------------------ a new installation


def test_a_new_installation_asks_for_no_vault_key() -> None:
    made = _new_installation(_client())

    assert made["authenticated"] is True
    assert made["unlocked"] is True
    # The one the app made for when no password can open it: shown in this answer, once.
    assert RECOVERY_KEY.match(made["recovery_key"] or "")
    # The first person ever signed in here is its owner.
    assert _user(OWNER["email"]).role == "owner"


def test_the_recovery_key_is_shown_once_and_never_again() -> None:
    client = _client()
    made = _new_installation(client)

    again = client.get("/api/v1/auth/session").json()

    assert again.get("recovery_key") is None
    assert made["recovery_key"] not in json.dumps(_stored_key())


def test_the_answer_that_carries_it_is_kept_by_nothing_on_the_way() -> None:
    """The first sign-in's answer is the one place the recovery key travels (D112). It is marked
    `no-store`, as the answer that hands over a new one is (D127): nothing between the server
    and the screen may keep a copy of it."""
    made = _sign_in(_client(), OWNER["email"], PASSWORD)

    assert RECOVERY_KEY.match(made.json()["recovery_key"] or "")
    assert made.headers.get("cache-control") == "no-store"


def test_after_a_restart_the_password_alone_opens_the_vault() -> None:
    client = _client()
    _new_installation(client)
    _restart()

    signed_in = _sign_in(client, OWNER["email"], PASSWORD)

    assert signed_in.status_code == 200, signed_in.text
    state = signed_in.json()
    assert state["vault_required"] is False
    assert state["authenticated"] is True
    assert secret_box.unlocked is True


def test_a_wrong_password_opens_nothing() -> None:
    client = _client()
    _new_installation(client)
    _restart()

    refused = _sign_in(client, OWNER["email"], "Wr0ng-password-1")

    assert refused.status_code == 401
    assert secret_box.unlocked is False


def test_the_stored_key_holds_no_password() -> None:
    client = _client()
    _new_installation(client)

    stored = json.dumps(_stored_key())

    assert PASSWORD not in stored
    assert OWNER["pin"] not in stored


# ------------------------------------------------------------------ the recovery key


def test_the_recovery_key_opens_the_vault_when_no_password_can() -> None:
    client = _client()
    recovery_key = _new_installation(client)["recovery_key"]
    _restart()

    with session_scope() as session:
        auth.unlock(session, recovery_key)

    assert secret_box.unlocked is True


def test_the_recovery_key_may_be_typed_loosely() -> None:
    """Lower case, spaces for the dashes, a dash forgotten: it is read off paper."""
    client = _client()
    recovery_key = _new_installation(client)["recovery_key"]
    _restart()
    typed = recovery_key.lower().replace("-", " ", 3).replace("-", "")

    with session_scope() as session:
        auth.unlock_with_any(session, typed)

    assert secret_box.unlocked is True


def _password_changed_on_saba_mobela(new: str) -> None:
    """Changed on the website, while this PC was off: nothing here could re-wrap the key."""
    _center.members[OWNER["email"]].password = new


@pytest.mark.parametrize("answer", ["the recovery key", "the previous password"])
def test_a_password_changed_while_the_vault_was_shut_opens_it_after_one_more_answer(
    answer: str,
) -> None:
    """The next sign-in proves the new password with Saba Center; the person's copy of the key
    is still under the old one. The recovery key — or that old password — opens the vault one
    time; from then on the new password does (D112, D115)."""
    client = _client()
    recovery_key = _new_installation(client)["recovery_key"]
    _restart()
    _password_changed_on_saba_mobela("A-new-passw0rd-here")

    asked = _sign_in(client, OWNER["email"], "A-new-passw0rd-here")
    assert asked.status_code == 200, asked.text
    assert asked.json()["vault_required"] is True

    opened = client.post(
        "/api/v1/auth/vault",
        json={
            "passphrase": recovery_key if answer == "the recovery key" else PASSWORD,
            "pending_id": asked.json()["vault_pending_id"],
        },
        headers=HEADERS,
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["authenticated"] is True
    _restart()

    assert _sign_in(client, OWNER["email"], "A-new-passw0rd-here").json()["vault_required"] is False
    assert secret_box.unlocked is True


def test_a_wrong_answer_at_the_vault_step_opens_nothing() -> None:
    client = _client()
    _new_installation(client)
    _restart()
    _password_changed_on_saba_mobela("A-new-passw0rd-here")
    asked = _sign_in(client, OWNER["email"], "A-new-passw0rd-here").json()

    refused = client.post(
        "/api/v1/auth/vault",
        json={"passphrase": "not-it-at-all", "pending_id": asked["vault_pending_id"]},
        headers=HEADERS,
    )

    assert refused.status_code == 401
    assert secret_box.unlocked is False


# ------------------------------------------------------------------ an installation made before


def test_an_installation_with_a_vault_key_asks_for_it_once_more_then_never() -> None:
    client = _client()
    with session_scope() as session:
        # A vault made before D112, with a key somebody chose and nobody's copy of it.
        auth.setup(session, "a-vault-key-for-the-test")
    _restart()

    asked = _sign_in(client, OWNER["email"], PASSWORD)
    assert asked.json()["vault_required"] is True
    opened = client.post(
        "/api/v1/auth/vault",
        json={
            "passphrase": "a-vault-key-for-the-test",
            "pending_id": asked.json()["vault_pending_id"],
        },
        headers=HEADERS,
    )
    assert opened.status_code == 200, opened.text
    _restart()

    again = _sign_in(client, OWNER["email"], PASSWORD)

    assert again.json()["vault_required"] is False
    assert secret_box.unlocked is True


# ------------------------------------------------------------------ people and passwords


def test_a_changed_password_opens_it_and_the_old_one_does_not() -> None:
    """Changed on Saba MoBeLa while the app was open: the next sign-in, with the vault's key in
    memory, makes the copy again under the new password."""
    client = _client()
    _new_installation(client)
    _password_changed_on_saba_mobela("N3w-password-for-it")
    again = _sign_in(_client(), OWNER["email"], "N3w-password-for-it")
    assert again.status_code == 200, again.text
    _restart()

    with session_scope() as session:
        owner = users.find_by_identifier(session, OWNER["email"])
        assert auth.vault_keys.open_with_password(session, owner, PASSWORD) is None
    signed_in = _sign_in(client, OWNER["email"], "N3w-password-for-it")

    assert signed_in.json()["vault_required"] is False
    assert secret_box.unlocked is True


def test_a_second_person_signed_in_while_it_is_open_opens_it_with_their_own_password() -> None:
    """A teammate switched on for TG Sell, signing in while the owner has it open: they arrive
    as a member, and their copy of the key is made then."""
    client = _client()
    _new_installation(client)
    added = _sign_in(_client(), OPERATOR["email"], OPERATOR["password"])
    assert added.status_code == 200, added.text
    assert _user(OPERATOR["email"]).role == "member"
    _restart()

    signed_in = _sign_in(client, OPERATOR["email"], OPERATOR["password"])

    assert signed_in.json()["vault_required"] is False
    assert secret_box.unlocked is True


def test_a_deleted_person_leaves_no_copy_of_the_key() -> None:
    client = _client()
    _new_installation(client)
    assert _sign_in(_client(), OPERATOR["email"], OPERATOR["password"]).status_code == 200
    added = _user(OPERATOR["email"])
    assert str(added.id) in _stored_key()["people"]

    deleted = client.delete(f"/api/v1/users/{added.id}", headers=HEADERS)

    assert deleted.status_code == 200, deleted.text
    assert str(added.id) not in _stored_key()["people"]


# ------------------------------------------------------------------ backups


def _another_pc(monkeypatch) -> None:
    """The disk is gone: no database, no keyring — and a process that just started."""
    secret_box.lock()
    auth.reset_for_tests()
    reset_engine()
    shutil.rmtree(get_settings().data_dir)
    monkeypatch.setattr(secrets_mod, "_machine_pepper", lambda: b"another-pcs-pepper")


@pytest.fixture
def _carried_off(tmp_path, monkeypatch):
    """A new installation's backup set, copied off the machine before the machine is lost."""
    client = _client()
    recovery_key = _new_installation(client)["recovery_key"]
    report = backup.run_backup()
    carried = {}
    for part in ("database", "key_file"):
        source = Path(report[part])
        carried[part] = Path(shutil.copy2(source, tmp_path / source.name))
    _another_pc(monkeypatch)
    return carried, recovery_key, tmp_path


def test_a_backup_opens_on_another_pc_with_the_owners_password(_carried_off) -> None:
    carried, _recovery_key, tmp_path = _carried_off

    restored = backup.restore_file(
        carried["database"], tmp_path / "app.db", key_file=carried["key_file"], passphrase=PASSWORD
    )

    assert Path(restored).stat().st_size > 0


def test_a_backup_opens_on_another_pc_with_the_recovery_key(_carried_off) -> None:
    carried, recovery_key, tmp_path = _carried_off

    restored = backup.restore_file(
        carried["database"],
        tmp_path / "app.db",
        key_file=carried["key_file"],
        passphrase=recovery_key,
    )

    assert Path(restored).stat().st_size > 0


def test_a_wrong_password_opens_no_backup(_carried_off) -> None:
    carried, _recovery_key, tmp_path = _carried_off

    with pytest.raises(Exception, match=r"(?i)does not open|does not unlock"):
        backup.restore_file(
            carried["database"],
            tmp_path / "app.db",
            key_file=carried["key_file"],
            passphrase="Wr0ng-password-1",
        )
