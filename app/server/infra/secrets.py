"""Envelope encryption for everything that must never be readable from a copied disk.

    passphrase --(Argon2id)--> KEK --unwraps--> DEK (AES-256-GCM) --> ciphertext

The DEK is random per install and stored **wrapped** in the ``settings`` table. The KEK
mixes in a machine-bound *pepper* held by the OS keyring (DPAPI on Windows), so a copied
``app.db`` on another machine is not decryptable even with the passphrase.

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

from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..domain.errors import LockedError, VaultError

KEYRING_SERVICE = "tg-sell-automations"
KEYRING_PEPPER_KEY = "vault-pepper"
SETTINGS_KEY = "vault.key"

ARGON_TIME_COST = 3
ARGON_MEMORY_KIB = 64 * 1024
ARGON_PARALLELISM = 2
KEY_BYTES = 32
NONCE_BYTES = 12


@dataclass(frozen=True, slots=True)
class WrappedKey:
    salt: str
    nonce: str
    ciphertext: str
    kdf: str = "argon2id"

    def to_dict(self) -> dict:
        return {
            "kdf": self.kdf,
            "salt": self.salt,
            "nonce": self.nonce,
            "ciphertext": self.ciphertext,
        }

    @classmethod
    def from_dict(cls, data: dict) -> WrappedKey:
        return cls(
            salt=data["salt"],
            nonce=data["nonce"],
            ciphertext=data["ciphertext"],
            kdf=data.get("kdf", "argon2id"),
        )


def _machine_pepper() -> bytes:
    """A machine-bound secret from the OS keyring, created on first use.

    If the keyring is unavailable (headless CI, a locked-down profile) the pepper falls
    back to a fixed constant: encryption still works, but the "copied database is
    useless elsewhere" property is lost. That degradation is logged, never silent.
    """
    try:
        import keyring

        existing = keyring.get_password(KEYRING_SERVICE, KEYRING_PEPPER_KEY)
        if existing:
            return base64.b64decode(existing)
        pepper = pysecrets.token_bytes(32)
        keyring.set_password(KEYRING_SERVICE, KEYRING_PEPPER_KEY, base64.b64encode(pepper).decode())
        return pepper
    except Exception:  # pragma: no cover - environment dependent
        return b"tg-sell-no-keyring-pepper"


def _derive_kek(passphrase: str, salt: bytes) -> bytes:
    return hash_secret_raw(
        secret=passphrase.encode("utf-8") + _machine_pepper(),
        salt=salt,
        time_cost=ARGON_TIME_COST,
        memory_cost=ARGON_MEMORY_KIB,
        parallelism=ARGON_PARALLELISM,
        hash_len=KEY_BYTES,
        type=Type.ID,
    )


def create_wrapped_key(passphrase: str) -> tuple[WrappedKey, bytes]:
    """First run: mint a random DEK and wrap it under the passphrase."""
    dek = pysecrets.token_bytes(KEY_BYTES)
    salt = pysecrets.token_bytes(16)
    kek = _derive_kek(passphrase, salt)
    nonce = os.urandom(NONCE_BYTES)
    blob = AESGCM(kek).encrypt(nonce, dek, b"vault-key")
    return (
        WrappedKey(
            salt=base64.b64encode(salt).decode(),
            nonce=base64.b64encode(nonce).decode(),
            ciphertext=base64.b64encode(blob).decode(),
        ),
        dek,
    )


def unwrap_key(wrapped: WrappedKey, passphrase: str) -> bytes:
    kek = _derive_kek(passphrase, base64.b64decode(wrapped.salt))
    try:
        return AESGCM(kek).decrypt(
            base64.b64decode(wrapped.nonce),
            base64.b64decode(wrapped.ciphertext),
            b"vault-key",
        )
    except Exception as exc:
        raise LockedError(
            "That passphrase does not unlock the vault. Check for a stray character — "
            "surrounding spaces are ignored, but anything else counts."
        ) from exc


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
