"""The app's Argon2 cost, as it ships.

The suite derives keys and hashes passwords at one pass over 1 MiB (``tests/conftest.py``), so
nothing else in it would notice the cost lowered in the code itself. These read the code's own
values, and they are what a vault's key and a person's password are made with.
"""

from __future__ import annotations

import pytest
from argon2 import PasswordHasher

from app.server.infra import secrets as vault_keys
from app.server.services import passwords

pytestmark = pytest.mark.production_argon2


def test_the_vaults_key_is_derived_at_64_mib_and_three_passes() -> None:
    assert vault_keys.ARGON_TIME_COST == 3
    assert vault_keys.ARGON_MEMORY_KIB == 64 * 1024
    assert vault_keys.ARGON_PARALLELISM == 2


def test_passwords_are_hashed_at_the_librarys_own_cost() -> None:
    # services/passwords.py keeps argon2-cffi's defaults on purpose, so they move with it.
    defaults = PasswordHasher()
    hasher = passwords._hasher
    assert (hasher.time_cost, hasher.memory_cost, hasher.parallelism) == (
        defaults.time_cost,
        defaults.memory_cost,
        defaults.parallelism,
    )
    assert hasher.memory_cost >= 64 * 1024
