"""Unlocking the vault, and the session tokens that keep it unlocked.

One operator, one passphrase. The passphrase unwraps the data key, so a locked app can
read no secret and (from P2) start no run. Session tokens live in memory only: a restart
locks the app, which is the behaviour you want for something holding credentials.
"""

from __future__ import annotations

import base64
import json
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
from . import app_settings, audit, twofa

MAX_FAILED_UNLOCKS = 5
MAX_FAILED_2FA = 5

#: The settings row that holds the sealed second factor. Its *presence* means enrolled; its
#: contents (the TOTP secret and the recovery-code hashes) are only readable once the vault
#: is unlocked, which is the whole point — the passphrase gates the secret, a live code gates
#: the session.
TWOFA_KEY = "twofa"


@dataclass
class _SessionToken:
    expires_at: datetime


_tokens: dict[str, _SessionToken] = {}
_failed_attempts = 0
_failed_2fa = 0

#: Enrolments begun but not yet confirmed, keyed by an opaque id. In memory only, so an
#: abandoned "Set up 2FA" leaves nothing sealed and nothing to clean up.
_pending_enrolments: dict[str, twofa.Enrolment] = {}


def _issue_token() -> str:
    token = pysecrets.token_urlsafe(32)
    _tokens[token] = _SessionToken(
        expires_at=utcnow() + timedelta(minutes=int(app_settings.value("session_ttl_minutes")))
    )
    return token


def twofa_enrolled(session: Session) -> bool:
    """Cheap and lock-safe: does the sealed-secret row exist. No decryption."""
    return session.get(SettingRow, TWOFA_KEY) is not None


def _load_twofa(session: Session) -> dict | None:
    """The decrypted second-factor config. Requires the vault to be unlocked."""
    row = session.get(SettingRow, TWOFA_KEY)
    if row is None:
        return None
    blob = base64.b64decode(row.value["enc"])
    data = secret_box.decrypt(blob, table="settings", column=TWOFA_KEY, row=TWOFA_KEY)
    assert data is not None
    return json.loads(data)


def _save_twofa(session: Session, config: dict) -> None:
    blob = secret_box.encrypt_json(config, table="settings", column=TWOFA_KEY, row=TWOFA_KEY)
    payload = {"enc": base64.b64encode(blob).decode("ascii")}
    row = session.get(SettingRow, TWOFA_KEY)
    if row is None:
        session.add(SettingRow(key=TWOFA_KEY, value=payload, updated_by="operator"))
    else:
        row.value = payload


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


def unlock(session: Session, passphrase: str) -> str | None:
    """Unwrap the key. Returns a session token, or ``None`` when a second factor is required.

    When 2FA is enrolled the vault is opened -- the process now holds the key and can read the
    sealed TOTP secret -- but the *browser* is granted nothing until a live code passes
    :func:`verify_2fa`. That split is the entire security value: the passphrase alone yields a
    readable secret and no session.
    """
    global _failed_attempts, _failed_2fa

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

    # The vault is open from here, whether or not a second factor is still owed — the process
    # holds the key. Jobs that could do nothing while it was locked become due again now; this
    # is the only moment they can be scheduled into a process able to decrypt anything.
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)

    if twofa_enrolled(session):
        _failed_2fa = 0
        audit.record(
            session, action="vault.unlocked_pending_2fa", entity_type="vault", entity_id="local"
        )
        return None

    audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
    return _issue_token()


def verify_2fa(session: Session, code: str) -> str:
    """Second step of unlock: a live TOTP code, or a one-time recovery code. Returns a token.

    Runnable only while the vault is unlocked (the passphrase step happened) and 2FA is
    enrolled. Attempts are capped; exhausting them **re-locks the vault**, dropping the key and
    forcing the passphrase again -- which closes the window in which someone who typed the
    passphrase could sit and brute-force the code.
    """
    global _failed_2fa

    if not secret_box.unlocked:
        raise LockedError("Unlock with your passphrase first.")
    config = _load_twofa(session)
    if config is None:
        raise ConflictError("Two-factor authentication is not set up.")
    if _failed_2fa >= MAX_FAILED_2FA:
        secret_box.lock()
        raise LockedError("Too many codes. Unlock with your passphrase again.")

    code = (code or "").strip()
    if twofa.verify_totp(config["secret"], code):
        _failed_2fa = 0
        audit.record(session, action="vault.twofa_verified", entity_type="vault", entity_id="local")
        return _issue_token()

    matched = twofa.match_recovery(code, config.get("recovery", []))
    if matched is not None:
        config["recovery"].remove(matched)
        _save_twofa(session, config)
        _failed_2fa = 0
        audit.record(
            session,
            action="vault.twofa_recovery_used",
            entity_type="vault",
            entity_id="local",
            after={"recovery_codes_left": len(config["recovery"])},
        )
        return _issue_token()

    _failed_2fa += 1
    audit.record(
        session,
        action="vault.twofa_failed",
        entity_type="vault",
        entity_id="local",
        after={"attempt": _failed_2fa},
    )
    if _failed_2fa >= MAX_FAILED_2FA:
        # Cap reached: drop the key now rather than on the next attempt, so the brute-force
        # window closes the instant it is exhausted. The passphrase must be entered again.
        secret_box.lock()
        raise LockedError("Too many codes. Unlock with your passphrase again.")
    raise LockedError("That code did not match. Check your authenticator app and try again.")


# --- enrolment (all require an authenticated, unlocked operator) -------------
def begin_2fa_enrolment(
    session: Session, *, account: str = "operator"
) -> tuple[str, twofa.Enrolment]:
    """Mint a secret + QR + recovery codes, held in memory until confirmed. Returns (id, enrol)."""
    if twofa_enrolled(session):
        raise ConflictError("Two-factor authentication is already set up. Turn it off first.")
    enrolment = twofa.begin_enrolment(account)
    pending_id = pysecrets.token_urlsafe(16)
    _pending_enrolments[pending_id] = enrolment
    return pending_id, enrolment


def confirm_2fa_enrolment(session: Session, pending_id: str, code: str) -> None:
    """Prove the authenticator works before it is sealed. One wrong code is not fatal."""
    enrolment = _pending_enrolments.get(pending_id)
    if enrolment is None:
        raise ConflictError("That enrolment expired. Start setting up two-factor again.")
    if not twofa.verify_totp(enrolment.secret, (code or "").strip()):
        raise LockedError("That code did not match the authenticator. Try the current one.")
    _save_twofa(
        session,
        {
            "secret": enrolment.secret,
            "recovery": [twofa.hash_recovery(c) for c in enrolment.recovery_codes],
            "enrolled_at": utcnow().isoformat(),
        },
    )
    _pending_enrolments.pop(pending_id, None)
    audit.record(session, action="vault.twofa_enrolled", entity_type="vault", entity_id="local")


def disable_2fa(session: Session) -> None:
    row = session.get(SettingRow, TWOFA_KEY)
    if row is not None:
        session.delete(row)
    _pending_enrolments.clear()
    audit.record(session, action="vault.twofa_disabled", entity_type="vault", entity_id="local")


def twofa_recovery_remaining(session: Session) -> int | None:
    """How many recovery codes are unused -- for the Settings panel. None when not enrolled."""
    if not secret_box.unlocked:
        return None
    config = _load_twofa(session)
    return len(config.get("recovery", [])) if config else None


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
    entry.expires_at = utcnow() + timedelta(minutes=int(app_settings.value("session_ttl_minutes")))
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
    authenticated = touch(token)
    enrolled = twofa_enrolled(session)
    return {
        "initialised": is_initialised(session),
        "unlocked": secret_box.unlocked,
        "authenticated": authenticated,
        "role": "operator",
        "sessions": len(_tokens),
        "twofa_enrolled": enrolled,
        # The vault is open, a second factor is set, and this browser has not passed it yet:
        # the passphrase step is done and the code step is what remains.
        "twofa_required": enrolled and secret_box.unlocked and not authenticated,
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
    global _failed_attempts, _failed_2fa
    _tokens.clear()
    _pending_enrolments.clear()
    _failed_attempts = 0
    _failed_2fa = 0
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
