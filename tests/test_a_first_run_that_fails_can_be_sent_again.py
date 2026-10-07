"""A first run that fails on one field can be fixed and sent again (bugs.md §10).

`POST /auth/setup` makes the vault and commits it before it judges the owner fields. An obvious
PIN, or a phone the claim rejects, therefore left a vault with nobody in it — and the form, sent
back to its first step to fix that one field, met *"This vault already has a key"* on every try
after. Found while setting up throwaway instances on a new machine, 2026-10-07.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.infra.db import session_scope
from app.server.services import auth
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
OWNER = {
    "username": "Rakib",
    "email": "Rakib@Example.com",
    "phone": "+44 7911 123456",
    "password": "Keeper-Pass-2026-x1",
    "full_name": "Md Rakib",
}
PIN = "48170"


@pytest.fixture()
def fresh(data_dir, monkeypatch: pytest.MonkeyPatch):
    """An installation nobody has set up: no development autounlock, no vault key."""
    from app.server import config
    from app.server.infra.models import SettingRow
    from app.server.main import create_app

    monkeypatch.delenv("TGSELL_PASSPHRASE", raising=False)
    config.reset_settings_cache()
    auth.reset_for_tests()
    with session_scope() as session:
        row = session.get(SettingRow, "vault.key")
        if row is not None:
            session.delete(row)
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as client:
        yield client


def _setup(client: TestClient, *, passphrase: str = TEST_PASSPHRASE, pin: str = PIN, **owner):
    body = {"passphrase": passphrase, **OWNER, **owner, "pin": pin}
    return client.post("/api/v1/auth/setup", json=body, headers=CSRF)


def _owners() -> bool:
    with session_scope() as session:
        return auth.users_exist(session)


def test_an_obvious_pin_can_be_fixed_and_the_form_sent_again(fresh) -> None:
    refused = _setup(fresh, pin="12345")
    assert refused.status_code == 422, refused.text
    assert not _owners()

    made = _setup(fresh)

    assert made.status_code == 200, made.text
    assert made.json()["authenticated"] is True
    assert fresh.get("/api/v1/accounts").status_code == 200


def test_a_rejected_phone_can_be_fixed_and_the_form_sent_again(fresh) -> None:
    refused = _setup(fresh, phone="+440000000000")
    assert refused.status_code == 422, refused.text

    made = _setup(fresh)

    assert made.status_code == 200, made.text
    assert made.json()["authenticated"] is True


def test_finishing_needs_the_vault_key_the_first_try_made(fresh) -> None:
    """Sending it again is not a way round the passphrase."""
    assert _setup(fresh, pin="12345").status_code == 422

    other = _setup(fresh, passphrase="another-key-entirely")

    assert other.status_code != 200
    assert not _owners()


def test_an_installation_with_an_owner_still_refuses_setup(fresh) -> None:
    assert _setup(fresh).status_code == 200

    again = _setup(fresh, username="Someone", email="someone@example.com")

    assert again.status_code == 409


def test_a_passphrase_alone_still_cannot_set_the_vault_up_twice(fresh) -> None:
    first = fresh.post("/api/v1/auth/setup", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    assert first.status_code == 200, first.text

    second = fresh.post("/api/v1/auth/setup", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)

    assert second.status_code == 409
