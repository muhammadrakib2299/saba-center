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

**Since 2026-11-12 nobody types the passphrase in the ordinary way of things (D112).** The same
DEK is kept once more for every person who can sign in here, under their own password — with
this machine's pepper for signing in, and, for an owner, without it as well, so that a backup
opens on a replacement PC with the owner's password. The passphrase is the *recovery key*: the
app makes one for a new installation, shows it once, and it is asked for only when no password
can open the vault. An installation made before keeps the passphrase it chose as its recovery
key.

Each ciphertext carries its own nonce and an AAD of ``(table, row, column)``, so a value
cannot be lifted from one row and pasted into another.

The ``.session`` files themselves stay plaintext on disk — Telethon must open them, and
decrypt-to-temp would leave plaintext in more places than it removes. That trade-off is
stated in docs/SECURITY.md rather than hidden.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets as pysecrets
from dataclasses import dataclass, replace
from functools import lru_cache

from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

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
    people: dict | None = None
    """The same DEK once more for each person who can sign in here, under their own password
    (**D112**), by user id: ``{"machine": wrap, "backup": wrap | None, "password_changed_at":
    iso}``. ``machine`` mixes in this machine's pepper and is what a sign-in opens; ``backup``
    is an owner's, without it, and is what a backup opens with on a replacement PC.
    ``password_changed_at`` is the person's at the moment the copy was made: a password changed
    where the vault was shut — a reset from a terminal — leaves the copy behind, and the
    mismatch says so without a guess at it."""

    def to_dict(self) -> dict:
        out = {
            "kdf": self.kdf,
            "salt": self.salt,
            "nonce": self.nonce,
            "ciphertext": self.ciphertext,
        }
        if self.recovery:
            out["recovery"] = self.recovery
        if self.people:
            out["people"] = self.people
        return out

    @classmethod
    def from_dict(cls, data: dict) -> WrappedKey:
        return cls(
            salt=data["salt"],
            nonce=data["nonce"],
            ciphertext=data["ciphertext"],
            kdf=data.get("kdf", "argon2id"),
            recovery=data.get("recovery"),
            people=data.get("people"),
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

    **On a server** (**D125**) there is no keyring to ask and the fallback would be the rule,
    so the pepper is a secret the server itself was given (``TGSELL_PEPPER``; the settings
    refuse to load in server mode without one). The keyring is not asked at all there.
    """
    from ..config import get_settings

    settings = get_settings()
    if settings.server_mode:
        assert settings.pepper is not None  # the settings would not have loaded
        return settings.pepper.encode("utf-8")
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
    return replace(wrapped, recovery=recovery)


def under_a_new_passphrase(wrapped: WrappedKey, dek: bytes, passphrase: str) -> WrappedKey:
    """The same key, wrapped under a new passphrase **in place of** the old one (**D127**).

    The passphrase — the recovery key — wraps the vault's key twice: with this machine's
    pepper, which is what opens at home, and without it, which is what a backup opened on a
    replacement PC needs. Both are made again here, so the passphrase from before opens
    neither. A new one that replaced only one half would leave the old one opening the other.

    Everybody's own copy (``people``) is carried over untouched. Those are wraps of the same
    key under their passwords, and nothing about the key or the passwords has changed.

    Each half is **opened before it is returned**, for the reason :func:`with_recovery_wrap`
    gives: a wrap that was written and does not open is found out on the day it is needed,
    which here would be the day every password is lost too.
    """
    machine = _wrap(dek, passphrase, pepper=_machine_pepper())
    recovery = _wrap(dek, passphrase, pepper=b"")
    if (
        _open(machine, passphrase, pepper=None) != dek
        or _open(recovery, passphrase, pepper=b"") != dek
    ):
        raise VaultError("The new recovery key did not open the vault after it was made.")
    return replace(
        wrapped,
        salt=machine["salt"],
        nonce=machine["nonce"],
        ciphertext=machine["ciphertext"],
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
            "That recovery key does not unlock the vault. Check for a stray character — "
            "surrounding spaces are ignored, but anything else counts."
        )
    return dek


# ------------------------------------------------------------------ the recovery key (D112)

#: Read off paper, so nothing that is mistaken for something else: no 0/O, 1/I/L, or U/V.
RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTWXYZ23456789"
RECOVERY_GROUPS = 6
RECOVERY_GROUP_LENGTH = 5
_RECOVERY_SHAPE = re.compile(rf"^[A-Z0-9]{{{RECOVERY_GROUPS * RECOVERY_GROUP_LENGTH}}}$")


def new_recovery_key() -> str:
    """Thirty characters in six groups — about 145 bits, far past guessing at Argon2id's cost.

    The vault's passphrase, for an installation made after **D112**: nobody chooses it,
    nobody types it in the ordinary way of things, and it is shown once.
    """
    raw = "".join(
        pysecrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_GROUPS * RECOVERY_GROUP_LENGTH)
    )
    return "-".join(
        raw[i : i + RECOVERY_GROUP_LENGTH] for i in range(0, len(raw), RECOVERY_GROUP_LENGTH)
    )


def passphrase_candidates(typed: str) -> list[str]:
    """What was typed, and — when it could be a recovery key — the recovery key it means.

    A recovery key is read off paper: lower case, spaces for dashes, a dash forgotten. Its
    canonical form is the one it was wrapped under. A passphrase somebody chose before **D112**
    is tried exactly as typed (less the surrounding spaces it always lost), and only that:
    case and dashes are part of a chosen one.
    """
    typed = (typed or "").strip()
    candidates = [typed] if typed else []
    squeezed = re.sub(r"[\s-]+", "", typed).upper()
    if _RECOVERY_SHAPE.match(squeezed):
        canonical = "-".join(
            squeezed[i : i + RECOVERY_GROUP_LENGTH]
            for i in range(0, len(squeezed), RECOVERY_GROUP_LENGTH)
        )
        if canonical not in candidates:
            candidates.append(canonical)
    return candidates


# ------------------------------------------------------------------ each person's copy (D112)


@dataclass(frozen=True, slots=True)
class PreparedCopy:
    """A person's password, already run through the KDF, waiting for the key it will wrap.

    Kept instead of the password across the two screens of a sign-in on a vault that has no
    copy for the person yet: the password is in hand at the first, the key only after the
    second. What waits is derived and salted for this one copy, never the password itself.
    """

    machine_salt: bytes
    machine_kek: bytes
    backup_salt: bytes | None = None
    backup_kek: bytes | None = None


def prepare_copy(password: str, *, backup: bool) -> PreparedCopy:
    """Run the password through the KDF for a copy: with this machine's pepper, and — for an
    owner — once more without it, for the backups."""
    machine_salt = pysecrets.token_bytes(16)
    backup_salt = pysecrets.token_bytes(16) if backup else None
    return PreparedCopy(
        machine_salt=machine_salt,
        machine_kek=_derive_kek(password, machine_salt, pepper=_machine_pepper()),
        backup_salt=backup_salt,
        backup_kek=_derive_kek(password, backup_salt, pepper=b"") if backup_salt else None,
    )


def _seal(dek: bytes, salt: bytes, kek: bytes) -> dict:
    nonce = os.urandom(NONCE_BYTES)
    return {
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(AESGCM(kek).encrypt(nonce, dek, b"vault-key")).decode(),
    }


def seal_copy(prepared: PreparedCopy, dek: bytes) -> dict:
    """The person's copy of the key: ``{"machine": wrap, "backup": wrap | None}``."""
    return {
        "machine": _seal(dek, prepared.machine_salt, prepared.machine_kek),
        "backup": (
            _seal(dek, prepared.backup_salt, prepared.backup_kek)
            if prepared.backup_salt is not None and prepared.backup_kek is not None
            else None
        ),
    }


def open_copy(copy: dict, password: str) -> bytes | None:
    """The key from a person's copy, with their password — on this machine, or with the backup
    half anywhere. ``None`` when neither opens."""
    if copy.get("machine"):
        dek = _open(copy["machine"], password, pepper=None)
        if dek is not None:
            return dek
    if copy.get("backup"):
        return _open(copy["backup"], password, pepper=b"")
    return None


# ------------------------------------------------------------------ the server's own copy (D129)

#: The settings row that holds the server's own copy of the vault's key. Its own row, and not
#: part of ``vault.key``, so the key file written beside every backup does not carry it.
SERVER_COPY_KEY = "vault.server_copy"

#: What the server's copy is wrapped under besides the pepper: a constant, and the salt made
#: from it. Neither is a secret and neither is in the data folder, so the key that opens the
#: copy is derived from the server's pepper **and nothing in the data folder** — the data
#: folder alone opens nothing. (A random salt would add nothing: the pepper is a 32-character
#: secret made on the server, not a password anybody could guess.)
_SERVER_COPY_LABEL = "saba-center: the server's own copy of the vault key"
_SERVER_COPY_SALT = hashlib.sha256(_SERVER_COPY_LABEL.encode("utf-8")).digest()[:16]
_SERVER_COPY_AAD = b"vault-key:server-copy"


def _server_kek() -> bytes:
    from ..config import get_settings

    if not get_settings().server_mode:
        # A PC's pepper is its keyring's, and a PC keeps no copy of its key to open by itself.
        raise VaultError("Only the copy on a server keeps a copy of the vault key of its own.")
    return _derive_kek(_SERVER_COPY_LABEL, _SERVER_COPY_SALT, pepper=_machine_pepper())


def seal_for_the_server(dek: bytes) -> dict:
    """The vault's key wrapped under a key derived from the server's pepper (``TGSELL_PEPPER``)
    and nothing in the data folder (**D129**). Opened before it is returned, for the reason
    :func:`with_recovery_wrap` gives."""
    kek = _server_kek()
    nonce = os.urandom(NONCE_BYTES)
    sealed = {
        "kdf": "argon2id",
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(AESGCM(kek).encrypt(nonce, dek, _SERVER_COPY_AAD)).decode(),
    }
    if open_for_the_server(sealed) != dek:
        raise VaultError("The server's copy of the vault key did not open after it was made.")
    return sealed


def open_for_the_server(copy: dict) -> bytes | None:
    """The vault's key from the server's copy, under this server's pepper — or ``None``: not a
    server, another pepper, or a copy that is not one."""
    try:
        kek = _server_kek()
        return AESGCM(kek).decrypt(
            base64.b64decode(copy["nonce"]),
            base64.b64decode(copy["ciphertext"]),
            _SERVER_COPY_AAD,
        )
    except Exception:
        return None


# ------------------------------------------------------------------ this installation's copy (D210)

#: The settings row that holds this installation's copy of the vault's key, with the marker of
#: the vault it was made for (``services/installation_vault``). Its own row, as the server's is.
INSTALLATION_COPY_KEY = "vault.installation_copy"

_INSTALLATION_COPY_INFO = b"saba-center installation copy of the vault key"
_INSTALLATION_COPY_AAD = b"vault-key:installation-copy"


def _installation_kek() -> bytes:
    from .installation_key import device_secret

    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=_INSTALLATION_COPY_INFO
    ).derive(device_secret())


def seal_for_the_installation(dek: bytes) -> dict:
    """The vault's key wrapped under a key derived from this installation's device secret
    (``installation_key.device_secret``, sealed by Windows) and nothing else (**D210**). Opened
    before it is returned, for the reason :func:`with_recovery_wrap` gives."""
    nonce = os.urandom(NONCE_BYTES)
    sealed = {
        "kdf": "hkdf-sha256",
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(
            AESGCM(_installation_kek()).encrypt(nonce, dek, _INSTALLATION_COPY_AAD)
        ).decode(),
    }
    if open_for_the_installation(sealed) != dek:
        raise VaultError(
            "This installation's copy of the vault key did not open after it was made."
        )
    return sealed


def open_for_the_installation(copy: dict) -> bytes | None:
    """The vault's key from this installation's copy — or ``None``: another installation's
    secret, or a copy that is not one."""
    try:
        return AESGCM(_installation_kek()).decrypt(
            base64.b64decode(copy["nonce"]),
            base64.b64decode(copy["ciphertext"]),
            _INSTALLATION_COPY_AAD,
        )
    except Exception:
        return None


# ------------------------------------------------------------------ a kept sign-in's copy (D208)

#: What marks a kept sign-in's copy as one, so it can never be opened as another kind of wrap —
#: a person's, the server's — nor another kind as it.
_KEPT_AAD = b"vault-key:kept-sign-in"


def seal_for_a_kept_sign_in(dek: bytes, token: str) -> dict:
    """The vault's key wrapped under a kept sign-in's own token (**D208**), on this PC.

    The token is what the app's window keeps in a cookie and this app never stores — only its
    hash, to find the row — so the copy opens for whoever holds that cookie **and** is on this
    PC: the key is derived from the token and the machine's pepper, as a person's own copy is
    from their password and the pepper. The data folder alone opens nothing, and neither does
    the cookie carried to another machine.

    The same KDF as everything else here. A token is 256 random bits and does not need
    stretching; it is run through Argon2id anyway so that there is one way a key is derived in
    this module, and the pepper goes in the one place it always has.

    Opened before it is returned, for the reason :func:`with_recovery_wrap` gives: a copy that
    was written and does not open is found out on the morning the app is opened again.
    """
    salt = pysecrets.token_bytes(16)
    kek = _derive_kek(token, salt, pepper=None)
    nonce = os.urandom(NONCE_BYTES)
    sealed = {
        "kdf": "argon2id",
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(AESGCM(kek).encrypt(nonce, dek, _KEPT_AAD)).decode(),
    }
    if open_for_a_kept_sign_in(sealed, token) != dek:
        raise VaultError("A kept sign-in's copy of the vault key did not open after it was made.")
    return sealed


def open_for_a_kept_sign_in(copy: dict, token: str) -> bytes | None:
    """The vault's key from a kept sign-in's copy, with its token, on the PC that made it — or
    ``None``: another token, another machine's pepper, or a copy that is not one."""
    try:
        kek = _derive_kek(token, base64.b64decode(copy["salt"]), pepper=None)
        return AESGCM(kek).decrypt(
            base64.b64decode(copy["nonce"]),
            base64.b64decode(copy["ciphertext"]),
            _KEPT_AAD,
        )
    except Exception:
        return None


def unwrap_with_anything(wrapped: WrappedKey, secret: str) -> bytes:
    """The key, opened by the recovery key or by the password of anyone who holds a copy.

    For the places that are not a person's own sign-in and cannot ask whose password it is:
    restoring a backup on a replacement PC, the command line, the scripts. The recovery key
    first, in every form it may have been typed; then every person's copy. Each try is a full
    KDF, so a wrong secret costs as many as there are copies — a handful, on a desk.
    """
    for candidate in passphrase_candidates(secret):
        try:
            return unwrap_key(wrapped, candidate)
        except LockedError:
            continue
    for copy in (wrapped.people or {}).values():
        dek = open_copy(copy, secret)
        if dek is not None:
            return dek
    raise LockedError(
        "That recovery key or password does not open the vault. A backup opens with the "
        "recovery key, or with the password of an owner of the installation it was taken from."
    )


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

    def key_to_wrap(self) -> bytes:
        """The data key itself, for wrapping a person's copy of it (**D112**) — nothing else."""
        if self._dek is None:
            raise LockedError("The vault is locked. Unlock it before touching secrets.")
        return self._dek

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
