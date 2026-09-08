"""A backup that cannot be restored is not a backup.

Phase 7.2, and it is two faults with one cause.

The vault's key is wrapped under ``passphrase + machine pepper``, where the pepper lives in the
OS keyring and never leaves the machine. That makes a *stolen* database useless elsewhere,
which is the property it was written for — and it makes an *honest* one useless elsewhere too.
§186 recorded the consequence plainly: **a backup cannot be restored on another machine.** The
app takes one every ten minutes and encrypts it carefully; none of them could have been opened
on a replacement PC. This installation has already needed a vault recovered once, on the night
of 2026-09-07, and only sidecars on disk made it possible.

So the DEK is wrapped a second time under the **passphrase alone**, and either wrap opens it.
The trade-off is real and worth stating rather than burying: a copied database is now only as
strong as the passphrase — still Argon2id, still expensive to guess, but no longer impossible
without the machine. The alternative is backups that are decoration.

The second fault is a documentation lie. ``_machine_pepper`` says of its fallback: *"That
degradation is logged, never silent."* It was silent — a bare ``except Exception: return`` — so
an installation running on the fixed constant, with the machine-binding quietly gone, looked
exactly like one that was fine.
"""

from __future__ import annotations

import pytest

from app.server.infra import secrets as vault_secrets

PASSPHRASE = "a-passphrase-that-is-long-enough-2026"


def test_the_key_opens_with_the_passphrase_alone(monkeypatch) -> None:
    """The restore case: another machine, another keyring, the same passphrase."""
    wrapped, dek = vault_secrets.create_wrapped_key(PASSPHRASE)

    # A different machine: its keyring holds a different pepper entirely.
    monkeypatch.setattr(vault_secrets, "_machine_pepper", lambda: b"a-completely-different-box")

    assert vault_secrets.unwrap_key(wrapped, PASSPHRASE) == dek


def test_the_machine_wrap_still_works_at_home() -> None:
    """The ordinary path is unchanged — same machine, same keyring."""
    wrapped, dek = vault_secrets.create_wrapped_key(PASSPHRASE)
    assert vault_secrets.unwrap_key(wrapped, PASSPHRASE) == dek


def test_the_wrong_passphrase_still_opens_nothing(monkeypatch) -> None:
    """Two doors, both locked. Adding a recovery wrap must not add a way in."""
    wrapped, _dek = vault_secrets.create_wrapped_key(PASSPHRASE)
    monkeypatch.setattr(vault_secrets, "_machine_pepper", lambda: b"a-completely-different-box")

    with pytest.raises(vault_secrets.LockedError):
        vault_secrets.unwrap_key(wrapped, "not-the-passphrase")


def test_a_key_wrapped_before_this_still_opens() -> None:
    """Every installation in existence has a wrap with no recovery half. It must keep
    working, on its own machine, exactly as it did."""
    wrapped, dek = vault_secrets.create_wrapped_key(PASSPHRASE)
    legacy = vault_secrets.WrappedKey.from_dict(
        {
            "salt": wrapped.salt,
            "nonce": wrapped.nonce,
            "ciphertext": wrapped.ciphertext,
            "kdf": wrapped.kdf,
        }
    )
    assert vault_secrets.unwrap_key(legacy, PASSPHRASE) == dek


def test_the_keyring_fallback_is_shouted_about(monkeypatch, capsys) -> None:
    """The docstring promised this and the code did not do it.

    Read from stdout rather than ``caplog``: this project logs through structlog, so the
    stdlib handler ``caplog`` attaches to never sees the event.
    """

    def no_keyring(*_a, **_k):
        raise RuntimeError("no keyring in this profile")

    monkeypatch.setattr(vault_secrets, "_keyring_pepper", no_keyring)
    vault_secrets._machine_pepper.cache_clear()
    try:
        pepper = vault_secrets._machine_pepper()
        printed = capsys.readouterr().out
    finally:
        vault_secrets._machine_pepper.cache_clear()

    assert pepper == vault_secrets.NO_KEYRING_PEPPER
    assert "vault.keyring_unavailable" in printed
    assert "error" in printed, (
        "an installation that has lost its machine binding must say so, loudly"
    )
