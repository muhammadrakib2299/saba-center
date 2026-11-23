"""This installation's copy of the vault key (**D210**).

A browser sign-in the website accepted opens the vault without the password, through a copy of
its key sealed to this installation. What must not work comes first: a copy older than the vault,
and a copy from another installation, each open nothing.
"""

from __future__ import annotations

import pytest

from app.server.config import get_settings
from app.server.infra import installation_key, secrets
from app.server.infra.db import session_scope
from app.server.infra.models import SettingRow
from app.server.infra.secrets import INSTALLATION_COPY_KEY, SETTINGS_KEY, WrappedKey, secret_box
from app.server.schema import ensure_schema
from app.server.services import auth, installation_vault


@pytest.fixture(autouse=True)
def _a_fresh_process():
    secret_box.lock()
    installation_vault.reset_for_tests()
    yield
    secret_box.lock()
    installation_vault.reset_for_tests()


@pytest.fixture
def db():
    ensure_schema()
    with session_scope() as session:
        auth.setup(session, "the owner's passphrase")
        yield session


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server (as ``test_the_app_on_a_server.py`` has it)."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", "https://center.example")
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", "172.28.0.10")
    monkeypatch.setenv("TGSELL_PEPPER", "a-secret-made-on-the-server-and-kept-there-0123456789")
    get_settings.cache_clear()


def test_a_copy_kept_with_the_vault_open_opens_it_again(db):
    assert installation_vault.keep(db)
    secret_box.lock()
    assert installation_vault.ready(db)
    assert installation_vault.open_for(db, whom="owner@example.com") and secret_box.unlocked


def test_nothing_is_kept_with_the_vault_shut(db):
    secret_box.lock()
    assert not installation_vault.keep(db) and not installation_vault.ready(db)


def test_a_current_copy_is_not_written_again(db):
    assert installation_vault.keep(db) and not installation_vault.keep(db)


def test_a_copy_older_than_the_vault_opens_nothing_and_is_removed(db):
    installation_vault.keep(db)
    row = db.get(SettingRow, SETTINGS_KEY)
    row.value = secrets.under_a_new_passphrase(
        WrappedKey.from_dict(row.value), secret_box.key_to_wrap(), "a new passphrase"
    ).to_dict()
    secret_box.lock()
    assert not installation_vault.ready(db)
    assert not installation_vault.open_for(db, whom="o") and not secret_box.unlocked
    assert db.get(SettingRow, INSTALLATION_COPY_KEY) is None


def test_a_copy_from_another_installation_opens_nothing(db):
    installation_vault.keep(db)
    secret_box.lock()
    (get_settings().data_dir / "installation.key").unlink()
    installation_key.reset_for_tests()  # a new device secret
    assert not installation_vault.open_for(db, whom="o") and not secret_box.unlocked


def test_a_server_keeps_no_installation_copy(db, server):
    assert not installation_vault.keep(db) and not installation_vault.ready(db)
