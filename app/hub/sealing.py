"""Sealed files and the file store's keys (D189; H-21, H-22, D223).

**Sealed to the intake key, on the client's PC.** A client's program seals each account's files
to the hub's intake key before anything leaves the PC. The hub's door keeps what arrives as it
came; only the worker, which alone holds the intake private key, opens it.

    sealed  = MAGIC "SBS1" | len(kid) (1 byte) | kid (ASCII) | ephemeral X25519 public key (32)
              | nonce (12) | AES-256-GCM(key, nonce, bundle, aad=everything before it)
    key     = HKDF-SHA256(X25519(ephemeral, intake), salt = ephemeral pub || intake pub,
                          info = "saba-intake/1"), 32 bytes

**What is sealed is one account's bundle**: its files (a ``.session`` and its ``.json``, as the
importer pairs them) behind a header that names them.

    bundle  = MAGIC "SBB1" | len(header) (4 bytes, big-endian) | header JSON
              {"v": 1, "files": [{"name": …, "size": …}, …]} | the files' bytes, in that order

**Kept under a key of its own (H-22).** The worker encrypts each accepted bundle with a fresh
data key (AES-256-GCM); the data key is wrapped by the master key, which is not in the database;
only the ciphertext is stored. An account's number is kept encrypted under a key derived from
the master key, and found by its **blind index**: an HMAC of the number under a key of its own,
so duplicates are found across every client without a readable list of numbers.

Pure: no database, no files. The client's program implements the same seal (Node's crypto).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SEAL_MAGIC = b"SBS1"
BUNDLE_MAGIC = b"SBB1"
SEAL_INFO = b"saba-intake/1"
NONCE = 12
#: A bundle carries one account: a handful of files at most.
MAX_BUNDLE_FILES = 8
MAX_HEADER = 4096


class SealError(ValueError):
    """A sealed file or a bundle that is not one -- said in a sentence the worker records."""


# ------------------------------------------------------------------ keys from settings


def x25519_private(value: str) -> X25519PrivateKey:
    """An X25519 private key from 32 raw bytes in base64 (url-safe or standard)."""
    raw = _b64(value)
    if len(raw) != 32:
        raise SealError("an X25519 private key is 32 bytes")
    return X25519PrivateKey.from_private_bytes(raw)


def x25519_public_raw(key: X25519PrivateKey | X25519PublicKey) -> bytes:
    public = key.public_key() if isinstance(key, X25519PrivateKey) else key
    return public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def secret_key(value: str, *, length: int = 32) -> bytes:
    raw = _b64(value)
    if len(raw) != length:
        raise SealError(f"a key is {length} bytes")
    return raw


def _b64(value: str) -> bytes:
    text = value.strip()
    padded = text + "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(padded.replace("+", "-").replace("/", "_"))
    except ValueError as error:
        raise SealError("not base64") from error


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


# ------------------------------------------------------------------ the seal


def _seal_key(shared: bytes, ephemeral: bytes, recipient: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=ephemeral + recipient, info=SEAL_INFO
    ).derive(shared)


def seal(plaintext: bytes, recipient: X25519PublicKey, kid: str) -> bytes:
    """``plaintext`` sealed to ``recipient`` -- what a client's program does to every bundle."""
    kid_bytes = kid.encode("ascii")
    if not 1 <= len(kid_bytes) <= 64:
        raise SealError("a key id is 1 to 64 characters")
    ephemeral = X25519PrivateKey.generate()
    ephemeral_raw = x25519_public_raw(ephemeral)
    recipient_raw = x25519_public_raw(recipient)
    key = _seal_key(ephemeral.exchange(recipient), ephemeral_raw, recipient_raw)
    nonce = os.urandom(NONCE)
    head = SEAL_MAGIC + bytes([len(kid_bytes)]) + kid_bytes + ephemeral_raw + nonce
    return head + AESGCM(key).encrypt(nonce, plaintext, head)


def sealed_kid(blob: bytes) -> str:
    """Which intake key a sealed file was sealed to, read from its header."""
    if len(blob) < 6 or not blob.startswith(SEAL_MAGIC):
        raise SealError("not a sealed file")
    size = blob[4]
    kid = blob[5 : 5 + size]
    if len(kid) != size or not size:
        raise SealError("a sealed file's header is cut short")
    try:
        return kid.decode("ascii")
    except UnicodeDecodeError:
        raise SealError("a sealed file names no key") from None


def unseal(blob: bytes, keys: dict[str, X25519PrivateKey]) -> bytes:
    """The bundle inside a sealed file, opened with the intake key it names."""
    kid = sealed_kid(blob)
    private = keys.get(kid)
    if private is None:
        raise SealError("sealed to a key this hub does not hold")
    offset = 5 + len(kid)
    ephemeral_raw = blob[offset : offset + 32]
    nonce = blob[offset + 32 : offset + 32 + NONCE]
    body = blob[offset + 32 + NONCE :]
    if len(ephemeral_raw) != 32 or len(nonce) != NONCE or len(body) < 16:
        raise SealError("a sealed file is cut short")
    head = blob[: offset + 32 + NONCE]
    shared = private.exchange(X25519PublicKey.from_public_bytes(ephemeral_raw))
    key = _seal_key(shared, ephemeral_raw, x25519_public_raw(private))
    try:
        return AESGCM(key).decrypt(nonce, body, head)
    except Exception:
        raise SealError("a sealed file does not open: changed, or sealed to another key") from None


# ------------------------------------------------------------------ the bundle


def bundle(files: list[tuple[str, bytes]]) -> bytes:
    """One account's files, in the form that is sealed."""
    if not 1 <= len(files) <= MAX_BUNDLE_FILES:
        raise SealError(f"a bundle holds 1 to {MAX_BUNDLE_FILES} files")
    header = json.dumps(
        {"v": 1, "files": [{"name": name, "size": len(data)} for name, data in files]},
        separators=(",", ":"),
    ).encode("utf-8")
    return BUNDLE_MAGIC + struct.pack(">I", len(header)) + header + b"".join(d for _, d in files)


def unbundle(data: bytes) -> list[tuple[str, bytes]]:
    """A bundle's files, each checked against what its header said."""
    if len(data) < 8 or not data.startswith(BUNDLE_MAGIC):
        raise SealError("not a bundle")
    (size,) = struct.unpack(">I", data[4:8])
    if size > MAX_HEADER or 8 + size > len(data):
        raise SealError("a bundle's header is not one")
    try:
        header = json.loads(data[8 : 8 + size])
    except (ValueError, RecursionError):  # RecursionError: nested past what the parser follows
        raise SealError("a bundle's header is not JSON") from None
    # A header of another shape -- a list, an entry that is not an object -- is refused here, as
    # every other bundle that is not one: it raised, and the batch it was in failed whole (the
    # audit of 2026-11-30, H-INTAKE-6).
    entries = header.get("files") if isinstance(header, dict) else None
    if not isinstance(header, dict) or header.get("v") != 1 or not isinstance(entries, list):
        raise SealError("a bundle of a kind this hub does not read")
    if not 1 <= len(entries) <= MAX_BUNDLE_FILES:
        raise SealError(f"a bundle holds 1 to {MAX_BUNDLE_FILES} files")
    out: list[tuple[str, bytes]] = []
    at = 8 + size
    for entry in entries:
        if not isinstance(entry, dict):
            raise SealError("a bundle names a file it does not describe")
        name, length = entry.get("name"), entry.get("size")
        if not isinstance(name, str) or not isinstance(length, int) or length < 0:
            raise SealError("a bundle names a file it does not describe")
        if "/" in name or "\\" in name or name in ("", ".", "..") or len(name) > 128:
            raise SealError("a bundle's file names a path, not a name")
        out.append((name, data[at : at + length]))
        at += length
    if at != len(data):
        raise SealError("a bundle's files are not the sizes its header says")
    if len({name for name, _ in out}) != len(out):
        raise SealError("a bundle names one file twice")
    return out


# ------------------------------------------------------------------ the file store's keys (H-22)


@dataclass(frozen=True, slots=True)
class MasterKey:
    """The key every account's data key is wrapped by, and the keys derived from it. Not in the
    database; given to the processes that need it by the deploy (D223)."""

    key_id: str
    key: bytes

    def _derived(self, info: bytes) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(self.key)

    def wrap(self, data_key: bytes, *, account: str) -> str:
        nonce = os.urandom(NONCE)
        aad = f"saba-dek/1:{self.key_id}:{account}".encode()
        return b64(nonce + AESGCM(self._derived(b"saba-hub/wrap/1")).encrypt(nonce, data_key, aad))

    def unwrap(self, wrapped: str, *, account: str) -> bytes:
        raw = _b64(wrapped)
        aad = f"saba-dek/1:{self.key_id}:{account}".encode()
        try:
            return AESGCM(self._derived(b"saba-hub/wrap/1")).decrypt(raw[:NONCE], raw[NONCE:], aad)
        except Exception:
            raise SealError(
                "a data key does not unwrap: another master key, or another account"
            ) from None

    def seal_number(self, phone: str, *, account: str) -> str:
        nonce = os.urandom(NONCE)
        key = self._derived(b"saba-hub/numbers/1")
        return b64(nonce + AESGCM(key).encrypt(nonce, phone.encode("ascii"), account.encode()))

    def open_number(self, sealed: str, *, account: str) -> str:
        raw = _b64(sealed)
        key = self._derived(b"saba-hub/numbers/1")
        return AESGCM(key).decrypt(raw[:NONCE], raw[NONCE:], account.encode()).decode("ascii")


def encrypt_file(plaintext: bytes, *, account: str) -> tuple[bytes, bytes]:
    """``plaintext`` under a fresh data key: (what is stored, the data key to wrap)."""
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(NONCE)
    stored = nonce + AESGCM(data_key).encrypt(nonce, plaintext, f"saba-file/1:{account}".encode())
    return stored, data_key


def decrypt_file(stored: bytes, data_key: bytes, *, account: str) -> bytes:
    try:
        return AESGCM(data_key).decrypt(
            stored[:NONCE], stored[NONCE:], f"saba-file/1:{account}".encode()
        )
    except Exception:
        raise SealError("a stored file does not open with its key") from None


def blind_index(phone_e164: str, key: bytes) -> str:
    """The number's fingerprint under the blind-index key: equal numbers, equal fingerprints,
    and no number from a fingerprint without the key."""
    return hmac.new(key, phone_e164.encode("ascii"), hashlib.sha256).hexdigest()


def derive_offer_key(signing_key: str | None, offer_key: str | None = None) -> bytes | None:
    """The door's HMAC key for cross-computer offer marks (todo §29).

    Prefers an explicit ``SABA_HUB_OFFER_KEY``; otherwise derives a domain-separated 32-byte key
    from ``SABA_HUB_SIGNING_KEY`` via HKDF-SHA256 so production works with zero extra env vars
    while keeping ``blind_key`` strictly worker-only (D223).
    """
    if offer_key:
        raw = _b64(offer_key)
        if len(raw) >= 16:
            return raw
    if signing_key:
        raw = _b64(signing_key)
        if raw:
            return HKDF(
                algorithm=hashes.SHA256(),
                length=32,
                salt=None,
                info=b"saba-hub/offer-index/1",
            ).derive(raw)
    return None
