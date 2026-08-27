"""Unlocking the vault, and the session tokens that keep it unlocked.

One operator, one passphrase. The passphrase unwraps the data key, so a locked app can
read no secret and (from P2) start no run. Session tokens live in memory only: a restart
locks the app, which is the behaviour you want for something holding credentials.
"""

from __future__ import annotations

import secrets as pysecrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import ConflictError, LockedError
from ..infra.db import utcnow
from ..infra.models import SettingRow
from ..infra.secrets import SETTINGS_KEY, WrappedKey, create_wrapped_key, secret_box, unwrap_key
from . import audit

MAX_FAILED_UNLOCKS = 5


@dataclass
class _SessionToken:
    expires_at: datetime


_tokens: dict[str, _SessionToken] = {}
_failed_attempts = 0


def is_initialised(session: Session) -> bool:
    return session.get(SettingRow, SETTINGS_KEY) is not None


def setup(session: Session, passphrase: str) -> None:
    passphrase = (passphrase or "").strip()
    if is_initialised(session):
        raise ConflictError("This vault already has a passphrase.")
    if len(passphrase) < 8:
        raise LockedError("Choose a passphrase of at least 8 characters.")

    wrapped, dek = create_wrapped_key(passphrase)
    session.add(SettingRow(key=SETTINGS_KEY, value=wrapped.to_dict(), updated_by="operator"))
    secret_box.unlock(dek)
    audit.record(session, action="vault.initialised", entity_type="vault", entity_id="local")


def unlock(session: Session, passphrase: str) -> str:
    """Returns a session token. Raises :class:`LockedError` on a wrong passphrase."""
    global _failed_attempts

    passphrase = (passphrase or "").strip()
    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        raise LockedError("This vault has no passphrase yet. Set one first.")
    if _failed_attempts >= MAX_FAILED_UNLOCKS:
        raise LockedError("Too many failed attempts. Restart the app to try again.")

    try:
        dek = unwrap_key(WrappedKey.from_dict(row.value), passphrase)
    except LockedError:
        _failed_attempts += 1
        audit.record(
            session,
            action="vault.unlock_failed",
            entity_type="vault",
            entity_id="local",
            after={"attempt": _failed_attempts},
        )
        raise

    _failed_attempts = 0
    secret_box.unlock(dek)
    token = pysecrets.token_urlsafe(32)
    _tokens[token] = _SessionToken(
        expires_at=utcnow() + timedelta(minutes=get_settings().session_ttl_minutes)
    )
    audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
    return token


def lock(token: str | None = None) -> None:
    """Drop the key from memory. An unattended unlocked app is an unattended vault."""
    if token:
        _tokens.pop(token, None)
    else:
        _tokens.clear()
    if not _tokens:
        secret_box.lock()


def touch(token: str | None) -> bool:
    """Validate a token and slide its expiry. Returns False when it is gone or stale."""
    if not token:
        return False
    entry = _tokens.get(token)
    if entry is None:
        return False
    if entry.expires_at < utcnow():
        _tokens.pop(token, None)
        if not _tokens:
            secret_box.lock()
        return False
    entry.expires_at = utcnow() + timedelta(minutes=get_settings().session_ttl_minutes)
    return True


def _classify_ip(ip: str) -> tuple[str, bool]:
    """Loopback and private addresses read as "Local"; anything else shows verbatim.

    This is the honest version of a "login location": a 127.0.0.1 has no city, and saying
    so plainly beats inventing one. Returns ``(label, is_local)``.
    """
    import ipaddress

    if not ip:
        return "", True
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip, False
    local = address.is_loopback or address.is_private or address.is_link_local
    return ("Local" if local else ip), local


def _describe_device(user_agent: str) -> str:
    """A short "Chrome on Windows" from a User-Agent, or "" when it is not worth guessing.

    Deliberately coarse: the footer wants the gist, not a fingerprint, and a wrong-but-
    confident parse of an exotic UA is worse than a blank.
    """
    if not user_agent:
        return ""
    ua = user_agent
    browser = next(
        (
            name
            for token, name in (
                ("Edg/", "Edge"),
                ("OPR/", "Opera"),
                ("Chrome/", "Chrome"),
                ("Firefox/", "Firefox"),
                ("Safari/", "Safari"),
            )
            if token in ua
        ),
        "",
    )
    system = next(
        (
            name
            for token, name in (
                ("Windows", "Windows"),
                ("Mac OS", "macOS"),
                ("Macintosh", "macOS"),
                ("Android", "Android"),
                ("iPhone", "iOS"),
                ("iPad", "iOS"),
                ("Linux", "Linux"),
            )
            if token in ua
        ),
        "",
    )
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or ""


def status(
    session: Session,
    *,
    token: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> dict:
    """Two different facts, deliberately separate.

    ``unlocked`` — this *process* holds the data key, so it can decrypt.
    ``authenticated`` — this *browser* holds a live session, so it may act.

    Autounlock (development) makes the first true without the second, and the UI must
    follow the second: otherwise it renders a working app in which every call 401s.
    """
    label, _local = _classify_ip(client_ip)
    return {
        "initialised": is_initialised(session),
        "unlocked": secret_box.unlocked,
        "authenticated": touch(token),
        "role": "operator",
        "sessions": len(_tokens),
        "client_ip": client_ip,
        "client_label": label,
        "device": _describe_device(user_agent),
    }


def autounlock_from_settings(session: Session) -> bool:
    """Development convenience: ``TGSELL_PASSPHRASE`` unlocks at startup.

    Never used in normal operation, and it still goes through the same KDF.
    """
    passphrase = (get_settings().passphrase or "").strip()
    if not passphrase:
        return False
    if not is_initialised(session):
        setup(session, passphrase)
        return True
    row = session.get(SettingRow, SETTINGS_KEY)
    assert row is not None
    secret_box.unlock(unwrap_key(WrappedKey.from_dict(row.value), passphrase))
    return True


def reset_for_tests() -> None:
    global _failed_attempts
    _tokens.clear()
    _failed_attempts = 0
    secret_box.lock()


def all_tokens() -> list[str]:
    return list(_tokens)


def _unexpired(session_token: str) -> bool:  # pragma: no cover - helper for tests
    entry = _tokens.get(session_token)
    return bool(entry and entry.expires_at > utcnow())


def issue_token_for_tests() -> str:  # pragma: no cover - test helper
    token = pysecrets.token_urlsafe(16)
    _tokens[token] = _SessionToken(expires_at=utcnow() + timedelta(minutes=60))
    return token


def select_setting(session: Session, key: str) -> SettingRow | None:
    return session.scalar(select(SettingRow).where(SettingRow.key == key))
