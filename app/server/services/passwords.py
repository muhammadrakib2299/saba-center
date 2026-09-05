"""Passwords: hashed with argon2id, checked in constant time, held to a small policy.

argon2 is already the vault's KDF (``infra/secrets``), so the same library hashes sign-in
passwords rather than a second one being added for the purpose. The parameters are the
library's current defaults — ``PasswordHasher`` re-hashes on verify when they move — and the
salt is per-hash, so two people with the same password hold different strings.

Nothing here ever logs, stores or returns a plaintext password. The one thing it hands back
besides a verdict is a *temporary* password for a reset, which the caller shows once.
"""

from __future__ import annotations

import re
import secrets as pysecrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from ..domain.errors import ValidationError

MIN_LENGTH = 10
MAX_LENGTH = 256

_hasher = PasswordHasher()

#: A hash of nothing in particular, verified against when the *user* does not exist — so a
#: sign-in for an unknown name costs the same time as one for a known name with a wrong
#: password, and the difference cannot be measured from outside.
#:
#: Minted on first use, not at import. Argon2id allocates 64 MiB for every hash, and this
#: module is imported by everything that imports the auth service — the CLI, the worker, every
#: test — so an import-time hash charged every process start for a sign-in that may never
#: happen, and once failed a CLI subprocess outright when the machine was short of memory.
_decoy_hash: str | None = None

_TEMP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"


def _decoy() -> str:
    global _decoy_hash
    if _decoy_hash is None:
        _decoy_hash = _hasher.hash(pysecrets.token_urlsafe(24))
    return _decoy_hash


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Constant-time as far as argon2 allows; a missing hash still costs a real verify."""
    try:
        _hasher.verify(stored_hash or _decoy(), password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return stored_hash is not None


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def check_policy(password: str, *, username: str = "", email: str = "") -> None:
    """Refuse the passwords that are not passwords. Says which rule, never the value."""
    if not isinstance(password, str) or len(password) < MIN_LENGTH:
        raise ValidationError(f"Choose a password of at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise ValidationError(f"A password cannot be longer than {MAX_LENGTH} characters.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValidationError("A password needs at least one letter and one digit.")
    lowered = password.lower()
    if username and len(username) >= 3 and username.lower() in lowered:
        raise ValidationError("A password must not contain your username.")
    local = (email or "").split("@", 1)[0].lower()
    if local and len(local) >= 3 and local in lowered:
        raise ValidationError("A password must not contain your email address.")


def temporary_password() -> str:
    """Twelve characters from an alphabet with no look-alikes, for a reset. Shown once."""
    return "".join(pysecrets.choice(_TEMP_ALPHABET) for _ in range(12))
