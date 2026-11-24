"""The key this installation receives account files from the hub under (H-31, H-32; D228).

X25519, made here once and sealed by Windows (``dpapi``) beside the installation key, in
``<data_dir>/delivery.key``. Only its public half ever leaves the PC: the hub seals each leased
account's data key to it, so nothing but this PC can open a file the hub sends it. A file this PC
cannot open (restored elsewhere, another Windows user) is set aside, never deleted, and a new key
made -- the hub then seals the live leases again, to the new one.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from ..config import get_settings
from . import dpapi
from .logging import get_logger

log = get_logger("delivery_key")

_FILE = "delivery.key"
_lock = threading.Lock()
_loaded: X25519PrivateKey | None = None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _raw(key: X25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )


def _write(path: Path, key: X25519PrivateKey) -> None:
    body = {
        "version": 1,
        "private": base64.b64encode(dpapi.protect(_raw(key))).decode(),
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


def _read(path: Path) -> X25519PrivateKey:
    body = json.loads(path.read_text(encoding="utf-8"))
    return X25519PrivateKey.from_private_bytes(dpapi.unprotect(base64.b64decode(body["private"])))


def private_key() -> X25519PrivateKey:
    global _loaded
    with _lock:
        if _loaded is None:
            path = get_settings().data_dir / _FILE
            made = False
            if path.exists():
                try:
                    _loaded = _read(path)
                except (dpapi.DpapiError, ValueError, KeyError):
                    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
                    os.replace(path, path.with_name(f"{_FILE}.unreadable-{stamp}"))
                    log.warning("delivery_key.replaced")
                    made = True
            else:
                made = True
            if made:
                _loaded = X25519PrivateKey.generate()
                _write(path, _loaded)
        return _loaded


def public_key() -> str:
    """The public half, as the hub takes it: 32 raw bytes, base64url without padding."""
    raw = (
        private_key()
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )
    return _b64url(raw)


def key_id() -> str:
    """The id the hub names this key by in what it seals (`app/hub/delivery.delivery_key_id`)."""
    raw = base64.urlsafe_b64decode(public_key() + "=")
    return _b64url(hashlib.sha256(raw).digest()[:12])


def reset_for_tests() -> None:
    global _loaded
    with _lock:
        _loaded = None
