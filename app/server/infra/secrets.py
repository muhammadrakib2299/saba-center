"""Envelope encryption for everything that must never be readable from a copied disk.

    passphrase --(Argon2id)--> KEK --unwraps--> DEK (AES-256-GCM) --> ciphertext

The DEK is random per install and stored **wrapped** in the ``settings`` table — twice.
The first wrap's KEK mixes in a machine-bound *pepper* held by the OS keyring (DPAPI on
Windows). The second, the *recovery* wrap, uses the passphrase alone, so that the key can be
opened on a machine whose keyring never held this one's pepper (§186): the replacement PC a
backup is restored onto. The same wrapped key is written beside every backup set (**W1**,
``services/backup``).

So the pepper no longer makes a copied ``app.db`` useless elsewhere, and this header said it
did for as long as that was half true. A copied database, or a copied backup set, is exactly
as strong as the passphrase: Argon2id at the cost below, per guess. That was chosen, twice
(:func:`create_wrapped_key`, :func:`with_recovery_wrap`), over backups nobody could open.

Each ciphertext carries its own nonce and an AAD of ``(table, row, column)``, so a value
cannot be lifted from one row and pasted into another.

The ``.session`` files themselves stay plaintext on disk — Telethon must open them, and
decrypt-to-temp would leave plaintext in more places than it removes. That trade-off is
stated in docs/SECURITY.md rather than hidden.
"""

from __future__ import annotations

import base64
import json
import os
import secrets as pysecrets
from dataclasses import dataclass
from functools import lru_cache

from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..domain.errors import LockedError, VaultError
from .logging import get_logger

KEYRING_SERVICE = "tg-sell-automations"
KEYRING_PEPPER_KEY = "vault-pepper"
SETTINGS_KEY = "vault.key"

ARGON_TIME_COST = 3
ARGON_MEMORY_KIB = 64 * 1024
ARGON_PARALLELISM = 2
KEY_BYTES = 32
NONCE_BYTES = 12

log = get_logger("secrets")


@dataclass(frozen=True, slots=True)
class WrappedKey:
    salt: str
    nonce: str
    ciphertext: str
    kdf: str = "argon2id"
    recovery: dict | None = None
    """The same DEK wrapped under the passphrase *alone*, so a backup can be opened on a
    machine whose keyring never held this one's pepper. ``None`` on every key minted before
    this existed, which still opens at home (§193)."""

    def to_dict(self) -> dict:
        out = {
            "kdf": self.kdf,
            "salt": self.salt,
            "nonce": self.nonce,
            "ciphertext": self.ciphertext,
        }
        if self.recovery:
            out["recovery"] = self.recovery
        return out

    @classmethod
    def from_dict(cls, data: dict) -> WrappedKey:
        return cls(
            salt=data["salt"],
            nonce=data["nonce"],
            ciphertext=data["ciphertext"],
            kdf=data.get("kdf", "argon2id"),
            recovery=data.get("recovery"),
        )


#: What the pepper falls back to when the OS keyring cannot be reached. Named, so the fallback
#: can be recognised rather than guessed at.
NO_KEYRING_PEPPER = b"tg-sell-no-keyring-pepper"


def _keyring_pepper() -> bytes:
    """Read the machine's pepper from the OS keyring, minting one on first use."""
    import keyring

    existing = keyring.get_password(KEYRING_SERVICE, KEYRING_PEPPER_KEY)
    if existing:
        return base64.b64decode(existing)
    pepper = pysecrets.token_bytes(32)
    keyring.set_password(KEYRING_SERVICE, KEYRING_PEPPER_KEY, base64.b64encode(pepper).decode())
    return pepper


@lru_cache(maxsize=1)
def _machine_pepper() -> bytes:
    """A machine-bound secret from the OS keyring, created on first use.

    If the keyring is unavailable (headless CI, a locked-down profile) the pepper falls back to
    a fixed constant: encryption still works, but the "copied database is useless elsewhere"
    property is gone.

    That degradation used to be **silent** -- a bare ``except Exception: return`` -- while this
    docstring claimed otherwise, so an installation running with no machine binding looked
    exactly like one that was fine. It is logged at ERROR now, because it is the difference
    between a stolen database being useless and being merely passphrase-protected.
    """
    try:
        return _keyring_pepper()
    except Exception as exc:  # pragma: no cover - environment dependent
        log.error(
            "vault.keyring_unavailable",
            error=str(exc)[:200],
            detail=(
                "the vault key is no longer bound to this machine; a copy of this database is "
                "now only as strong as the passphrase"
            ),
        )
        return NO_KEYRING_PEPPER


def _derive_kek(passphrase: str, salt: bytes, *, pepper: bytes | None = None) -> bytes:
    return hash_secret_raw(
        secret=passphrase.encode("utf-8") + (_machine_pepper() if pepper is None else pepper),
        salt=salt,
        time_cost=ARGON_TIME_COST,
        memory_cost=ARGON_MEMORY_KIB,
        parallelism=ARGON_PARALLELISM,
        hash_len=KEY_BYTES,
        type=Type.ID,
    )


def _wrap(dek: bytes, passphrase: str, *, pepper: bytes) -> dict:
    salt = pysecrets.token_bytes(16)
    kek = _derive_kek(passphrase, salt, pepper=pepper)
    nonce = os.urandom(NONCE_BYTES)
    blob = AESGCM(kek).encrypt(nonce, dek, b"vault-key")
    return {
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(blob).decode(),
    }


def create_wrapped_key(passphrase: str) -> tuple[WrappedKey, bytes]:
    """First run: mint a random DEK and wrap it twice.

    The first wrap mixes in this machine's keyring pepper, which is what makes a *stolen*
    database useless elsewhere. The second uses the passphrase alone, and exists because the
    first made an *honest* database useless elsewhere too: this app takes an encrypted backup
    every ten minutes, and until now not one of them could have been opened on a replacement
    PC (§186). A backup that cannot be restored is decoration.

    The trade-off is real and belongs in the open: a copied database is now only as strong as
    the passphrase. Still Argon2id with the same cost, so guessing is expensive -- but no
    longer impossible without the machine. Against backups that cannot be restored, on an
    installation that has already had to recover its vault once, that is the better bargain.
    """
    dek = pysecrets.token_bytes(KEY_BYTES)
    machine = _wrap(dek, passphrase, pepper=_machine_pepper())
    return (
        WrappedKey(
            salt=machine["salt"],
            nonce=machine["nonce"],
            ciphertext=machine["ciphertext"],
            recovery=_wrap(dek, passphrase, pepper=b""),
        ),
        dek,
    )


def with_recovery_wrap(wrapped: WrappedKey, dek: bytes, passphrase: str) -> WrappedKey | None:
    """The same key with its passphrase-only half added, or ``None`` when it already has one.

    A key minted before the recovery wrap existed (§186) opens on the machine whose keyring
    holds its pepper and nowhere else. That was survivable while the only copy of the key was
    in ``app.db``; it is not once the key is written beside every backup (**W1**), because a
    key file that only the dead machine could open is the same brick as no key file at all.

    The caller holds the passphrase at exactly one moment, the one where the vault is opened,
    so this is called there. The machine wrap is carried over untouched: nothing that opens
    today stops opening. And the new half is **opened before it is returned** — a wrap that
    was written but does not open would be found out on the replacement PC, which is the one
    place it cannot be repaired from.
    """
    if wrapped.recovery:
        return None
    recovery = _wrap(dek, passphrase, pepper=b"")
    if _open(recovery, passphrase, pepper=b"") != dek:
        raise VaultError("The recovery half of the vault key did not open after it was made.")
    return WrappedKey(
        salt=wrapped.salt,
        nonce=wrapped.nonce,
        ciphertext=wrapped.ciphertext,
        kdf=wrapped.kdf,
        recovery=recovery,
    )


def _open(part: dict, passphrase: str, *, pepper: bytes | None) -> bytes | None:
    try:
        kek = _derive_kek(passphrase, base64.b64decode(part["salt"]), pepper=pepper)
        return AESGCM(kek).decrypt(
            base64.b64decode(part["nonce"]),
            base64.b64decode(part["ciphertext"]),
            b"vault-key",
        )
    except Exception:
        return None


def unwrap_key(wrapped: WrappedKey, passphrase: str) -> bytes:
    """Open the vault key with either wrap.

    The machine wrap is tried first because it is the ordinary case and the one that keeps the
    stronger property. The recovery wrap is what lets a backup be opened on a replacement PC,
    where this machine's keyring pepper does not exist and never will. A key minted before the
    recovery half existed simply has none, and still opens at home.
    """
    machine = {"salt": wrapped.salt, "nonce": wrapped.nonce, "ciphertext": wrapped.ciphertext}
    dek = _open(machine, passphrase, pepper=None)
    if dek is None and wrapped.recovery:
        dek = _open(wrapped.recovery, passphrase, pepper=b"")
    if dek is None:
        raise LockedError(
            "That vault key does not unlock the vault. Check for a stray character — "
            "surrounding spaces are ignored, but anything else counts."
        )
    return dek


class SecretBox:
    """Holds the data key for the life of the process. Dropped on lock."""

    def __init__(self) -> None:
        self._dek: bytes | None = None

    @property
    def unlocked(self) -> bool:
        return self._dek is not None

    def unlock(self, dek: bytes) -> None:
        self._dek = dek

    def lock(self) -> None:
        self._dek = None

    def _key(self) -> AESGCM:
        if self._dek is None:
            raise LockedError("The vault is locked. Unlock it before touching secrets.")
        return AESGCM(self._dek)

    @staticmethod
    def _aad(table: str, column: str, row: str | int | None) -> bytes:
        return f"{table}:{column}:{row if row is not None else '-'}".encode()

    def encrypt(
        self,
        plaintext: str | bytes | None,
        *,
        table: str,
        column: str,
        row: str | int | None = None,
    ) -> bytes | None:
        if plaintext is None or plaintext == "":
            return None
        data = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._key().encrypt(nonce, data, self._aad(table, column, row))

    def decrypt(
        self, blob: bytes | None, *, table: str, column: str, row: str | int | None = None
    ) -> bytes | None:
        if not blob:
            return None
        if len(blob) <= NONCE_BYTES:
            raise VaultError("Stored ciphertext is truncated.")
        nonce, body = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
        try:
            return self._key().decrypt(nonce, body, self._aad(table, column, row))
        except LockedError:
            raise
        except Exception as exc:
            raise VaultError(
                "A stored secret could not be decrypted — wrong key, or the row moved."
            ) from exc

    def encrypt_json(
        self, payload: dict, *, table: str, column: str, row: str | int | None = None
    ) -> bytes:
        blob = self.encrypt(
            json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            table=table,
            column=column,
            row=row,
        )
        assert blob is not None
        return blob


#: Process-wide box. The API unlocks it; ``lock`` drops the key from memory.
secret_box = SecretBox()
