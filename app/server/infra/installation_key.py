"""This installation's own key, and the DPoP proofs it signs (**D210**, RFC 9449).

The exe signs in through the person's browser, and every token the gateway then issues is bound
to a key (``cnf.jkt``): a token copied off this PC is useless without the key that signed for it.
That key is made here, once per installation, and never leaves the PC. Beside it sits a 32-byte
device secret, for what later wants one per-installation secret.

**Where it lives.** ``<data_dir>/installation.key``, JSON ``{"version", "private", "secret",
"sealed"}``; the private key and the secret are each sealed by Windows (``dpapi``) and
base64-encoded. ``sealed`` records whether sealing really happened (``dpapi.SEALS``), so a file
written off Windows is never mistaken for one Windows can open.

**What a file this PC cannot open becomes.** A data folder restored on another PC, or opened by
another Windows user, holds a file DPAPI refuses. It is renamed aside
(``installation.key.unreadable-<UTC time>``, never deleted) and a new key is made: the old
tokens were bound to the old key and cannot be used again anyway, so signing in afresh is the
only way on.

**What a key the sign-in server revoked becomes** (the sign-in review's SI5). The Admin Portal
can revoke one member's installation, and the website then refuses the key for good and says
to sign in again "to set it up as a new computer". :func:`replace` does what that asks: the file
is set aside the same way (``installation.key.revoked-<UTC time>``) and a new key is made, which
the website registers as a new computer at the next sign-in.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..config import get_settings
from . import dpapi
from .logging import get_logger

log = get_logger("installation_key")

_FILE = "installation.key"

_lock = threading.Lock()
_loaded: tuple[Ed25519PrivateKey, bytes] | None = None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _raw_private(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )


def _write(path: Path, key: Ed25519PrivateKey, device_secret: bytes) -> None:
    body = {
        "version": 1,
        "private": base64.b64encode(dpapi.protect(_raw_private(key))).decode(),
        "secret": base64.b64encode(dpapi.protect(device_secret)).decode(),
        "sealed": dpapi.SEALS,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=_FILE + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(body, fh)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read(path: Path) -> tuple[Ed25519PrivateKey, bytes]:
    body = json.loads(path.read_text(encoding="utf-8"))
    raw = dpapi.unprotect(base64.b64decode(body["private"]))
    device_secret = dpapi.unprotect(base64.b64decode(body["secret"]))
    return Ed25519PrivateKey.from_private_bytes(raw), device_secret


def _set_aside(path: Path, why: str = "unreadable") -> None:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    aside = path.with_name(f"{_FILE}.{why}-{stamp}")
    os.replace(path, aside)
    log.warning("installation_key.replaced", set_aside=aside.name, why=why)


def _make(path: Path) -> tuple[Ed25519PrivateKey, bytes]:
    key = Ed25519PrivateKey.generate()
    device_secret = secrets.token_bytes(32)
    _write(path, key, device_secret)
    return key, device_secret


def _load() -> tuple[Ed25519PrivateKey, bytes]:
    global _loaded
    with _lock:
        if _loaded is None:
            path = get_settings().data_dir / _FILE
            if path.exists():
                try:
                    _loaded = _read(path)
                except (dpapi.DpapiError, ValueError, KeyError):
                    _set_aside(path)
                    _loaded = _make(path)
            else:
                _loaded = _make(path)
        return _loaded


def replace(*, why: str) -> None:
    """Set this installation's key aside and make a new one, now: the sign-in server refused the
    old one for good (``why="revoked"``). Its device secret goes with it, so whatever was sealed
    with that is the caller's to drop. The file is renamed aside, never deleted."""
    global _loaded
    with _lock:
        path = get_settings().data_dir / _FILE
        if path.exists():
            _set_aside(path, why)
        _loaded = _make(path)


def public_jwk() -> dict[str, str]:
    """The public half as a JWK: public members only."""
    raw = (
        _load()[0]
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )
    return {"crv": "Ed25519", "kty": "OKP", "x": _b64url(raw)}


def thumbprint() -> str:
    """The JWK thumbprint (RFC 7638), which is what a token's ``cnf.jkt`` names."""
    canonical = json.dumps(public_jwk(), sort_keys=True, separators=(",", ":")).encode()
    return _b64url(hashlib.sha256(canonical).digest())


def device_secret() -> bytes:
    """This installation's 32-byte secret, kept with the key."""
    return _load()[1]


#: How far the sign-in server's clock is ahead of this PC's, in seconds, as its answers' ``Date``
#: header said (D218). A proof's ``iat`` is the website's time, not this PC's: the website takes
#: a proof at most 5 s from the future and 60 s from the past, and a PC's clock that runs a few
#: seconds fast made every call to it fail.
_clock_offset = 0.0

#: The furthest a ``Date`` header is believed: a day. Anything further is not a clock to follow.
_MAX_OFFSET = 86_400.0


def note_server_time(server_epoch: float, *, local_epoch: float | None = None) -> None:
    """Learn the sign-in server's clock from one of its answers."""
    global _clock_offset
    offset = server_epoch - (time.time() if local_epoch is None else local_epoch)
    if abs(offset) <= _MAX_OFFSET:
        _clock_offset = offset


def clock_offset() -> float:
    return _clock_offset


def dpop_proof(*, htm: str, htu: str, access_token: str | None = None) -> str:
    """One DPoP proof JWT for a request of method ``htm`` to the exact URL ``htu``.

    ``access_token`` is given when the proof travels with a token (adds ``ath``). Its ``iat`` is
    the sign-in server's time as last learned (:func:`note_server_time`)."""
    claims: dict[str, str | int] = {
        "htm": htm,
        "htu": htu,
        "iat": int(time.time() + _clock_offset),
        "jti": secrets.token_urlsafe(18),
    }
    if access_token is not None:
        claims["ath"] = _b64url(hashlib.sha256(access_token.encode()).digest())
    return jwt.encode(
        claims,
        _load()[0],
        algorithm="EdDSA",
        headers={"typ": "dpop+jwt", "jwk": public_jwk()},
    )


def reset_for_tests() -> None:
    """Forget the in-memory copy only; the file stays. The clock's offset goes too."""
    global _loaded, _clock_offset
    with _lock:
        _loaded = None
    _clock_offset = 0.0
