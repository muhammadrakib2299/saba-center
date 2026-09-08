"""Who is signed in, and what unlocked the vault. Two different facts, kept apart.

``unlocked`` — this *process* holds the data key. The vault passphrase is the one thing that
can produce it (``infra/secrets``), and that is the passphrase's whole job. It is the access
key to the machine's secrets, and it stays one.

``authenticated`` — this *browser* holds a live session, and since 2026-09-05 a session names
a **person**: a row in ``users`` with a username, an email, a password of their own, a role,
and a history of every time they tried to sign in. A session is still an in-memory token in
an ``HttpOnly`` cookie, still slides with use, and still dies with the process — a restart
signs everyone out, which is the behaviour you want for something holding credentials.

**The path that existed before still exists.** An installation with a vault and no users —
every installation on the morning this shipped — unlocks with the passphrase alone, exactly
as it did, and is handed a *legacy* session that may do everything. The screen then invites
whoever is holding it to claim the installation as its owner; the moment that happens the
passphrase stops issuing sessions and the sign-in form takes over (**D55**). Nothing in the
database was migrated to get there, and nothing had to be.

Brute force is answered per name and per address, with a lockout that is written down as
its own kind of attempt; the passphrase keeps its older, blunter rule of five tries and then
a restart.
"""

from __future__ import annotations

import base64
import json
import secrets as pysecrets
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import AppError, ConflictError, LockedError
from ..domain.states import LoginStatus, UserRole
from ..domain.user_agents import parse_user_agent
from ..infra.db import session_scope, utcnow
from ..infra.models import SettingRow, User
from ..infra.secrets import SETTINGS_KEY, WrappedKey, create_wrapped_key, secret_box, unwrap_key
from . import app_settings, audit, login_history, passwords, permissions, twofa, users

MAX_FAILED_UNLOCKS = 5
MAX_FAILED_2FA = 5

#: The settings row that holds the installation-wide sealed second factor — the one that
#: existed before people did. Its *presence* means enrolled; its contents are only readable
#: once the vault is unlocked. It is moved onto the first owner when the installation is
#: claimed, and from then on every second factor lives on a user row.
TWOFA_KEY = "twofa"

#: How long a sign-in that is waiting for its second factor may wait.
PENDING_LOGIN_TTL = timedelta(minutes=5)

#: The role name a passphrase-only session reports. Not a :class:`UserRole`: it is what an
#: installation with no people yet calls the one person at the keyboard.
LEGACY_ROLE = "operator"


class AuthError(AppError):
    code = "auth.invalid_credentials"
    http_status = 401
    title = "Sign-in failed"


class VaultLockedError(AppError):
    code = "auth.vault_locked"
    http_status = 401
    title = "The vault is locked"


class RateLimitedError(AppError):
    code = "auth.rate_limited"
    http_status = 429
    title = "Too many attempts"


@dataclass(frozen=True, slots=True)
class Principal:
    """The person behind a request, resolved from the session cookie on every call."""

    kind: str
    """``user`` — a row in ``users`` · ``legacy`` — the passphrase-only session."""
    user_id: int | None
    username: str
    role: str
    permissions: frozenset[str]
    session_id: str
    token: str
    must_change_password: bool = False

    def allows(self, key: str) -> bool:
        return key in self.permissions


@dataclass
class _SessionToken:
    expires_at: datetime
    session_id: str
    username: str
    user_id: int | None = None
    created_at: datetime = field(default_factory=utcnow)
    ip: str = ""
    device: str = ""
    user_agent: str = ""


@dataclass
class _PendingLogin:
    user_id: int
    identifier: str
    ip: str
    user_agent: str
    created_at: datetime = field(default_factory=utcnow)
    attempts: int = 0


@dataclass(frozen=True, slots=True)
class LoginResult:
    token: str | None
    pending_id: str | None
    user: User | None


_tokens: dict[str, _SessionToken] = {}
_failed_attempts = 0
_failed_2fa = 0

#: Enrolments begun but not yet confirmed, keyed by an opaque id and scoped to the user who
#: began them (``None`` for the legacy installation-wide factor). In memory only, so an
#: abandoned "Set up 2FA" leaves nothing sealed and nothing to clean up.
_pending_enrolments: dict[str, tuple[int | None, twofa.Enrolment, datetime]] = {}

#: How long a begun enrolment waits for its code. The dictionary above only ever grew: an
#: abandoned *Set up* left its secret in memory for the life of the process.
ENROLMENT_TTL = timedelta(minutes=15)

#: Sign-ins that have passed the password and are waiting for a code.
_pending_logins: dict[str, _PendingLogin] = {}

#: Brute-force accounting: recent failures per ``id:<identifier>`` and ``ip:<address>``, and
#: the moment each key is refused until. A user's own lockout is also written to the row so
#: it survives a restart.
_failures: dict[str, deque[datetime]] = {}
_lockouts: dict[str, datetime] = {}

#: Sessions that ended without a database session to hand — an expiry noticed inside a
#: request that has none — waiting to be stamped onto their ``login_events`` row.
_closures: list[tuple[str, str]] = []


# ------------------------------------------------------------------- tokens


def _new_session_id() -> str:
    return pysecrets.token_urlsafe(9)


def _ttl() -> timedelta:
    return timedelta(minutes=int(app_settings.value("session_ttl_minutes")))


def _issue_token(
    *,
    user: User | None = None,
    ip: str = "",
    user_agent: str = "",
    session_id: str | None = None,
) -> str:
    token = pysecrets.token_urlsafe(32)
    _tokens[token] = _SessionToken(
        expires_at=utcnow() + _ttl(),
        session_id=session_id or _new_session_id(),
        username=user.username if user is not None else audit.ANONYMOUS_OPERATOR,
        user_id=user.id if user is not None else None,
        ip=ip,
        device=parse_user_agent(user_agent).label,
        user_agent=user_agent,
    )
    return token


def _drop_token(token: str, *, reason: str) -> None:
    entry = _tokens.pop(token, None)
    if entry is not None and entry.user_id is not None:
        _closures.append((entry.session_id, reason))
    if not _tokens:
        # An unattended unlocked app is an unattended vault: with the last session gone the
        # key goes too, and the next person in supplies the passphrase.
        secret_box.lock()


def flush_closures(session: Session) -> None:
    """Write down every session that ended since the last chance to. Cheap when empty."""
    while _closures:
        session_id, reason = _closures.pop()
        login_history.close(session, session_id, reason=reason)


def touch(token: str | None, *, slide: bool = True) -> bool:
    """Validate a token and, unless told otherwise, slide its expiry.

    Returns False when it is gone or stale. ``slide=False`` is for the shell's own
    ``/auth/session`` poll: a browser left open on the sign-in state asked every thirty
    seconds, every ask moved the expiry on, and the idle timeout SECURITY.md promises never
    once fired. Reading whether you are signed in is not activity.
    """
    if not token:
        return False
    entry = _tokens.get(token)
    if entry is None:
        return False
    if entry.expires_at < utcnow():
        _drop_token(token, reason="expired")
        return False
    if slide:
        entry.expires_at = utcnow() + _ttl()
    return True


def actor_for_token(token: str | None) -> str | None:
    """The username on a live session, without touching the database or the expiry."""
    if not token:
        return None
    entry = _tokens.get(token)
    if entry is None or entry.expires_at < utcnow():
        return None
    return entry.username


def principal_for(
    token: str | None, session: Session | None = None, *, slide: bool = True
) -> Principal | None:
    """Who this token is, right now — or ``None`` when it is not a session at all.

    A user session is checked against the row on every call, so a deactivation, a deletion or
    a role change takes effect on the person's very next request rather than at their next
    sign-in. One primary-key read; the alternative is a session that outlives its authority.

    Pass the request's own ``session`` when the row may have been written in *this*
    transaction — a sign-in, a claim — because a second connection cannot see an uncommitted
    insert, and a person it cannot see is a person it would sign out.
    """
    if not touch(token, slide=slide):
        return None
    assert token is not None
    entry = _tokens[token]
    if entry.user_id is None:
        return Principal(
            kind="legacy",
            user_id=None,
            username=audit.ANONYMOUS_OPERATOR,
            role=LEGACY_ROLE,
            permissions=permissions.ALL,
            session_id=entry.session_id,
            token=token,
        )
    if session is not None:
        return _principal_from_row(session, entry, token)
    with session_scope() as scoped:
        return _principal_from_row(scoped, entry, token)


def _principal_from_row(session: Session, entry: _SessionToken, token: str) -> Principal | None:
    user = session.get(User, entry.user_id)
    if user is None or user.deleted_at is not None or not user.active:
        _drop_token(token, reason="revoked")
        flush_closures(session)
        return None
    if user.username != entry.username:
        entry.username = user.username  # a rename follows the session
    return Principal(
        kind="user",
        user_id=user.id,
        username=user.username,
        role=UserRole(user.role).value,
        permissions=permissions.permissions_for(user.role, user.extra_permissions),
        session_id=entry.session_id,
        token=token,
        must_change_password=bool(user.must_change_password),
    )


def sessions_for(user_id: int, *, current_token: str | None = None) -> list[dict]:
    now = utcnow()
    out = []
    # A snapshot: sync route handlers run in worker threads while the middleware reads the
    # same dictionary on the event loop, and iterating a dict another thread pops from is a
    # ``RuntimeError`` — rare, and a 500 on the sessions page when it happens.
    for token, entry in list(_tokens.items()):
        if entry.user_id != user_id or entry.expires_at < now:
            continue
        out.append(
            {
                "session_id": entry.session_id,
                "created_at": entry.created_at,
                "expires_at": entry.expires_at,
                "ip": entry.ip,
                "device": entry.device,
                "current": token == current_token,
            }
        )
    return sorted(out, key=lambda s: s["created_at"], reverse=True)


def revoke_sessions(
    user_id: int, *, except_token: str | None = None, reason: str = "revoked"
) -> int:
    """End every live session of one person — all of them, or all but the one asking."""
    doomed = [
        token
        for token, entry in _tokens.items()
        if entry.user_id == user_id and token != except_token
    ]
    for token in doomed:
        _drop_token(token, reason=reason)
    return len(doomed)


def _revoke_legacy_sessions() -> int:
    doomed = [token for token, entry in _tokens.items() if entry.user_id is None]
    for token in doomed:
        _tokens.pop(token, None)
    return len(doomed)


# ------------------------------------------------------------ brute force


def _limits() -> tuple[int, timedelta]:
    return (
        int(app_settings.value("login_max_failures")),
        timedelta(minutes=int(app_settings.value("login_lockout_minutes"))),
    )


def _locked_until(key: str) -> datetime | None:
    until = _lockouts.get(key)
    if until is None:
        return None
    if until <= utcnow():
        _lockouts.pop(key, None)
        return None
    return until


def _note_failure(key: str) -> datetime | None:
    """Count one failure; returns the lockout moment if this one crossed the line."""
    limit, window = _limits()
    now = utcnow()
    bucket = _failures.setdefault(key, deque())
    while bucket and bucket[0] < now - window:
        bucket.popleft()
    bucket.append(now)
    if len(bucket) >= limit:
        bucket.clear()
        until = now + window
        _lockouts[key] = until
        return until
    return None


def _clear_failures(key: str) -> None:
    _failures.pop(key, None)
    _lockouts.pop(key, None)


# --------------------------------------------------------------- the vault


def twofa_enrolled(session: Session, user: User | None = None) -> bool:
    """Cheap and lock-safe: is a sealed factor present. No decryption."""
    if user is not None:
        return user.twofa_enc is not None
    return session.get(SettingRow, TWOFA_KEY) is not None


def _load_twofa(session: Session) -> dict | None:
    """The decrypted installation-wide second factor. Requires the vault to be unlocked."""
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


def _load_user_twofa(user: User) -> dict | None:
    if user.twofa_enc is None:
        return None
    data = secret_box.decrypt(user.twofa_enc, table="users", column="twofa", row=user.id)
    assert data is not None
    return json.loads(data)


def _save_user_twofa(user: User, config: dict | None) -> None:
    if config is None:
        user.twofa_enc = None
        return
    user.twofa_enc = secret_box.encrypt_json(config, table="users", column="twofa", row=user.id)


def is_initialised(session: Session) -> bool:
    return session.get(SettingRow, SETTINGS_KEY) is not None


def users_exist(session: Session) -> bool:
    return users.count_users(session) > 0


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


def _open_vault(session: Session, passphrase: str) -> None:
    """Unwrap the key with the passphrase, counting failures the old blunt way."""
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

    # The vault is open from here. Jobs that could do nothing while it was locked become due
    # again now; this is the only moment they can be scheduled into a process able to decrypt
    # anything.
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)


def unlock(
    session: Session, passphrase: str, *, client_ip: str = "", user_agent: str = ""
) -> str | None:
    """Unwrap the key. Returns a session token, or ``None`` when something more is owed.

    Three endings. With no users yet, this is the whole sign-in and a legacy session comes
    back — unless the installation-wide second factor is enrolled, in which case the vault is
    open, the browser has nothing, and :func:`verify_2fa` finishes it. With users, the
    passphrase opens the vault for the process and issues no session at all: the person
    signs in as themselves next, and ``status()`` says so (``login_required``).
    """
    global _failed_2fa

    _open_vault(session, passphrase)

    if users_exist(session):
        audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
        return None

    if twofa_enrolled(session):
        _failed_2fa = 0
        audit.record(
            session, action="vault.unlocked_pending_2fa", entity_type="vault", entity_id="local"
        )
        return None

    audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
    return _issue_token(ip=client_ip, user_agent=user_agent)


# ------------------------------------------------------------------ sign in


def _complete_login(
    session: Session, user: User, *, identifier: str, ip: str, user_agent: str
) -> str:
    """The password (and the code, if any) passed: write it down and hand back a session."""
    now = utcnow()
    session_id = _new_session_id()
    login_history.record(
        session,
        user=user,
        identifier=identifier,
        status=LoginStatus.SUCCESS,
        ip=ip,
        user_agent=user_agent,
        session_id=session_id,
    )
    user.login_count = (user.login_count or 0) + 1
    user.last_login_at = now
    user.last_login_ip = ip[:64]
    user.locked_until = None
    if user.first_login_at is None:
        user.first_login_at = now
    _clear_failures(f"id:{identifier.strip().lower()}")
    audit.record(
        session,
        action="auth.login",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
        after={"ip": ip, "device": parse_user_agent(user_agent).label},
    )
    return _issue_token(user=user, ip=ip, user_agent=user_agent, session_id=session_id)


def _record_failure(
    session: Session,
    *,
    user: User | None,
    identifier: str,
    reason: str,
    ip: str,
    user_agent: str,
    count: bool = True,
) -> None:
    login_history.record(
        session,
        user=user,
        identifier=identifier,
        status=LoginStatus.FAILED,
        reason=reason,
        ip=ip,
        user_agent=user_agent,
    )
    audit.record(
        session,
        action="auth.login_failed",
        actor=user.username if user is not None else "anonymous",
        entity_type="user",
        entity_id=user.id if user is not None else None,
        after={"identifier": identifier.strip().lower()[:254], "reason": reason, "ip": ip},
    )
    if user is not None:
        user.failed_login_count = (user.failed_login_count or 0) + 1
        user.last_failed_at = utcnow()
    if count:
        until = _note_failure(f"id:{identifier.strip().lower()}")
        # No per-address bucket. This app answers on 127.0.0.1 and nowhere else -- §186 made
        # the host check cover every route and §193 removed the flag that could turn it off --
        # so every request shares one address, and counting failures against it meant five
        # wrong passwords in one browser tab shut *every* browser on this PC out of *every*
        # account for the full window. That is a denial of service the operator performs on
        # themselves, guarding a door that anything reaching 127.0.0.1 has already walked past:
        # it is running on their machine, with the database file, the vault directory and the
        # session cookies in reach without ever meeting this form.
        #
        # The per-identifier lockout above is the real guard and is untouched. An address
        # bucket earns its place again the day this app listens somewhere else, and that is a
        # different product, not a boolean.
        if until is not None and user is not None:
            user.locked_until = until
    # The request is about to end in an error, and the request's transaction rolls back on
    # an error. The record of the failure *is* the outcome of this request, so it is committed
    # here, before the refusal is raised — otherwise a brute force leaves no trace at all.
    session.commit()


def _refuse_locked(
    session: Session,
    *,
    user: User | None,
    identifier: str,
    until: datetime,
    ip: str,
    user_agent: str,
) -> None:
    login_history.record(
        session,
        user=user,
        identifier=identifier,
        status=LoginStatus.LOCKED,
        reason="rate_limited",
        ip=ip,
        user_agent=user_agent,
    )
    audit.record(
        session,
        action="auth.login_locked",
        actor=user.username if user is not None else "anonymous",
        entity_type="user",
        entity_id=user.id if user is not None else None,
        after={"identifier": identifier.strip().lower()[:254], "ip": ip},
    )
    session.commit()  # same reason as in _record_failure: the refusal must leave its row
    wait = max(1, int((until - utcnow()).total_seconds() // 60) + 1)
    raise RateLimitedError(
        f"Too many failed sign-ins. Try again in {wait} minute{'s' if wait != 1 else ''}."
    )


def login(
    session: Session,
    *,
    identifier: str,
    password: str,
    passphrase: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> LoginResult:
    """Email or username, plus the password — and the vault passphrase when the vault is shut.

    Order matters and is deliberate. The lockout is checked before anything else, so a
    locked name costs no password check and is written down as ``locked``. The password is
    checked before the vault, so a wrong password is a wrong password whatever state the
    vault is in, and every wrong one counts. The vault comes next: the passphrase is the
    machine's key and one person opening it is enough for everyone. Then the second factor.
    """
    flush_closures(session)
    identifier = (identifier or "").strip()
    key = identifier.lower()
    if not identifier or not password:
        raise AuthError("Enter your username or email, and your password.")
    if not users_exist(session):
        raise ConflictError(
            "Nobody has an account here yet. Unlock with the passphrase and claim the "
            "installation as its owner."
        )

    user = users.find_by_identifier(session, identifier)

    until = _locked_until(f"id:{key}")
    if until is None and user is not None and user.locked_until and user.locked_until > utcnow():
        until = user.locked_until
    if until is not None:
        _refuse_locked(
            session,
            user=user,
            identifier=identifier,
            until=until,
            ip=client_ip,
            user_agent=user_agent,
        )

    if not passwords.verify_password(user.password_hash if user else None, password):
        _record_failure(
            session,
            user=user,
            identifier=identifier,
            reason="bad_password" if user is not None else "unknown_user",
            ip=client_ip,
            user_agent=user_agent,
        )
        raise AuthError("That username or email and password do not match.")
    assert user is not None
    if passwords.needs_rehash(user.password_hash):
        # The library's parameters moved under us; a verified sign-in is the one moment the
        # plaintext is in hand to re-hash with the current ones.
        user.password_hash = passwords.hash_password(password)

    if not user.active:
        _record_failure(
            session,
            user=user,
            identifier=identifier,
            reason="inactive",
            ip=client_ip,
            user_agent=user_agent,
            count=False,
        )
        raise AuthError("This account has been deactivated. Ask an owner to reactivate it.")

    if not secret_box.unlocked:
        if not (passphrase or "").strip():
            _record_failure(
                session,
                user=user,
                identifier=identifier,
                reason="vault_locked",
                ip=client_ip,
                user_agent=user_agent,
                count=False,
            )
            raise VaultLockedError(
                "The vault is locked. Enter the vault passphrase as well to open it."
            )
        try:
            _open_vault(session, passphrase or "")
        except LockedError:
            _record_failure(
                session,
                user=user,
                identifier=identifier,
                reason="bad_passphrase",
                ip=client_ip,
                user_agent=user_agent,
            )
            raise
        audit.record(
            session,
            action="vault.unlocked",
            actor=user.username,
            entity_type="vault",
            entity_id="local",
        )

    if user.twofa_enc is not None:
        _expire_pending_logins()
        pending_id = pysecrets.token_urlsafe(16)
        _pending_logins[pending_id] = _PendingLogin(
            user_id=user.id, identifier=identifier, ip=client_ip, user_agent=user_agent
        )
        return LoginResult(token=None, pending_id=pending_id, user=user)

    token = _complete_login(
        session, user, identifier=identifier, ip=client_ip, user_agent=user_agent
    )
    return LoginResult(token=token, pending_id=None, user=user)


def _expire_pending_logins() -> None:
    cutoff = utcnow() - PENDING_LOGIN_TTL
    for pending_id in [k for k, v in _pending_logins.items() if v.created_at < cutoff]:
        _pending_logins.pop(pending_id, None)


def pending_login_valid(pending_id: str | None) -> bool:
    _expire_pending_logins()
    return bool(pending_id) and pending_id in _pending_logins


def verify_2fa(
    session: Session,
    code: str,
    *,
    pending_id: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> str:
    """The code step. Returns a session token.

    With a ``pending_id`` this finishes a person's sign-in against *their* sealed factor: a
    live TOTP code or one of their recovery codes, five tries, then the sign-in is discarded
    and counts as a failure for the lockout. Without one it is the installation-wide factor of
    an unclaimed installation, unchanged: runnable only while the vault is open from the
    passphrase, and exhausting the attempts **re-locks the vault**.
    """
    global _failed_2fa

    code = (code or "").strip()
    if pending_id:
        _expire_pending_logins()
        pending = _pending_logins.get(pending_id)
        if pending is None:
            raise ConflictError("That sign-in has expired. Enter your password again.")
        user = session.get(User, pending.user_id)
        if user is None or user.deleted_at is not None or not user.active:
            _pending_logins.pop(pending_id, None)
            raise AuthError("This account is no longer available.")
        if not secret_box.unlocked:
            _pending_logins.pop(pending_id, None)
            raise VaultLockedError("The vault has been locked since you signed in. Start again.")
        config = _load_user_twofa(user)
        if config is None:
            # Enrolment was removed between the two steps: nothing more is owed.
            _pending_logins.pop(pending_id, None)
            return _complete_login(
                session, user, identifier=pending.identifier, ip=client_ip, user_agent=user_agent
            )
        matched = None
        if twofa.verify_totp(config["secret"], code):
            matched = "totp"
        else:
            hit = twofa.match_recovery(code, config.get("recovery", []))
            if hit is not None:
                config["recovery"].remove(hit)
                _save_user_twofa(user, config)
                matched = "recovery"
                audit.record(
                    session,
                    action="auth.twofa_recovery_used",
                    actor=user.username,
                    entity_type="user",
                    entity_id=user.id,
                    after={"recovery_codes_left": len(config["recovery"])},
                )
        if matched is not None:
            _pending_logins.pop(pending_id, None)
            return _complete_login(
                session, user, identifier=pending.identifier, ip=client_ip, user_agent=user_agent
            )

        pending.attempts += 1
        exhausted = pending.attempts >= MAX_FAILED_2FA
        _record_failure(
            session,
            user=user,
            identifier=pending.identifier,
            reason="twofa_failed",
            ip=client_ip,
            user_agent=user_agent,
            count=exhausted,
        )
        if exhausted:
            _pending_logins.pop(pending_id, None)
            raise AuthError("Too many codes. Enter your password again to start over.")
        raise AuthError("That code did not match. Check your authenticator app and try again.")

    # --- the installation-wide factor, for an installation nobody has claimed ---------
    if not secret_box.unlocked:
        raise LockedError("Unlock with your passphrase first.")
    config = _load_twofa(session)
    if config is None:
        raise ConflictError("Two-factor authentication is not set up.")
    if _failed_2fa >= MAX_FAILED_2FA:
        secret_box.lock()
        raise LockedError("Too many codes. Unlock with your passphrase again.")

    if twofa.verify_totp(config["secret"], code):
        _failed_2fa = 0
        audit.record(session, action="vault.twofa_verified", entity_type="vault", entity_id="local")
        return _issue_token(ip=client_ip, user_agent=user_agent)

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
        return _issue_token(ip=client_ip, user_agent=user_agent)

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


def claim_installation(
    session: Session,
    *,
    username: str,
    email: str,
    phone: str,
    password: str,
    full_name: str = "",
    client_ip: str = "",
    user_agent: str = "",
) -> tuple[User, str]:
    """The first person becomes the owner. Once, while the vault is open, before any user.

    The installation-wide second factor, if one was enrolled, moves onto this person: it was
    theirs — nobody else could have enrolled it — and from here every factor is per user.
    Every passphrase-only session is ended, this browser's included; the token handed back
    is the owner's own.
    """
    if not secret_box.unlocked:
        raise LockedError("Unlock the vault with the passphrase first.")
    if users_exist(session):
        raise ConflictError("This installation already has an owner. Sign in instead.")

    user = users.create_user(
        session,
        username=username,
        email=email,
        phone=phone,
        password=password,
        full_name=full_name,
        role=UserRole.OWNER,
        created_by=None,
        phone_required=True,
        actor=username,
    )
    row = session.get(SettingRow, TWOFA_KEY)
    if row is not None:
        _save_user_twofa(user, _load_twofa(session))
        session.delete(row)
    audit.record(
        session,
        action="installation.claimed",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
        note=f"{user.username} is the owner of this installation",
        after={"migrated_twofa": row is not None},
    )
    ended = _revoke_legacy_sessions()
    if ended:
        audit.record(
            session,
            action="session.revoked",
            actor=user.username,
            entity_type="vault",
            entity_id="local",
            after={"legacy_sessions": ended},
        )
    token = _complete_login(
        session, user, identifier=user.username, ip=client_ip, user_agent=user_agent
    )
    return user, token


def logout(session: Session, token: str | None, *, reason: str = "logout") -> None:
    """End this browser's session. The vault locks with the last one, as it always has."""
    if not token:
        return
    entry = _tokens.get(token)
    if entry is None:
        return
    if entry.user_id is not None:
        audit.record(
            session,
            action="auth.logout",
            actor=entry.username,
            entity_type="user",
            entity_id=entry.user_id,
            after={"reason": reason},
        )
    _drop_token(token, reason=reason)
    flush_closures(session)


def lock_vault(session: Session, *, actor: str | None = None) -> int:
    """Drop the key and end **every** session, whoever holds it. Returns how many ended."""
    ended = 0
    for token in list(_tokens):
        _drop_token(token, reason="vault_locked")
        ended += 1
    secret_box.lock()
    _pending_logins.clear()
    audit.record(
        session,
        action="vault.locked",
        actor=actor,
        entity_type="vault",
        entity_id="local",
        after={"sessions_ended": ended},
    )
    flush_closures(session)
    return ended


def lock(token: str | None = None) -> None:
    """Drop the key from memory. Kept for the callers that predate people: the CLI, the
    tests, and a legacy session's own lock button. ``lock_vault`` is the audited version."""
    if token:
        _drop_token(token, reason="vault_locked")
    else:
        for entry in list(_tokens.values()):
            if entry.user_id is not None:
                _closures.append((entry.session_id, "vault_locked"))
        _tokens.clear()
    _pending_logins.clear()
    if not _tokens:
        secret_box.lock()


# --- enrolment (all require an authenticated, unlocked principal) ------------


def begin_2fa_enrolment(
    session: Session, *, account: str = "operator", user: User | None = None
) -> tuple[str, twofa.Enrolment]:
    """Mint a secret + QR + recovery codes, held in memory until confirmed. Returns (id, enrol)."""
    if not secret_box.unlocked:
        raise LockedError("The vault is locked. Unlock it to set up two-factor.")
    if twofa_enrolled(session, user):
        raise ConflictError("Two-factor authentication is already set up. Turn it off first.")
    label = user.username if user is not None else account
    _expire_enrolments()
    enrolment = twofa.begin_enrolment(label)
    pending_id = pysecrets.token_urlsafe(16)
    _pending_enrolments[pending_id] = (
        user.id if user is not None else None,
        enrolment,
        utcnow() + ENROLMENT_TTL,
    )
    return pending_id, enrolment


def _expire_enrolments() -> None:
    """Forget every begun enrolment whose quarter of an hour is up."""
    now = utcnow()
    for pending_id in [k for k, v in _pending_enrolments.items() if v[2] < now]:
        _pending_enrolments.pop(pending_id, None)


def confirm_2fa_enrolment(
    session: Session, pending_id: str, code: str, *, user: User | None = None
) -> None:
    """Prove the authenticator works before it is sealed. One wrong code is not fatal."""
    _expire_enrolments()
    found = _pending_enrolments.get(pending_id)
    if found is None or found[0] != (user.id if user is not None else None):
        raise ConflictError("That enrolment expired. Start setting up two-factor again.")
    _owner, enrolment, _expires = found
    if not twofa.verify_totp(enrolment.secret, (code or "").strip()):
        raise LockedError("That code did not match the authenticator. Try the current one.")
    config = {
        "secret": enrolment.secret,
        "recovery": [twofa.hash_recovery(c) for c in enrolment.recovery_codes],
        "enrolled_at": utcnow().isoformat(),
    }
    if user is not None:
        _save_user_twofa(user, config)
        audit.record(
            session,
            action="auth.twofa_enrolled",
            actor=user.username,
            entity_type="user",
            entity_id=user.id,
        )
    else:
        _save_twofa(session, config)
        audit.record(session, action="vault.twofa_enrolled", entity_type="vault", entity_id="local")
    _pending_enrolments.pop(pending_id, None)


def disable_2fa(session: Session, *, user: User | None = None, actor: str | None = None) -> None:
    if user is not None:
        _save_user_twofa(user, None)
        audit.record(
            session,
            action="auth.twofa_disabled",
            actor=actor or user.username,
            entity_type="user",
            entity_id=user.id,
            note=user.username,
        )
    else:
        row = session.get(SettingRow, TWOFA_KEY)
        if row is not None:
            session.delete(row)
        audit.record(session, action="vault.twofa_disabled", entity_type="vault", entity_id="local")
    for pending_id in [
        k for k, v in _pending_enrolments.items() if v[0] == (user.id if user else None)
    ]:
        _pending_enrolments.pop(pending_id, None)


def twofa_recovery_remaining(session: Session, user: User | None = None) -> int | None:
    """How many recovery codes are unused -- for the Settings panel. None when not enrolled."""
    if not secret_box.unlocked:
        return None
    config = _load_user_twofa(user) if user is not None else _load_twofa(session)
    return len(config.get("recovery", [])) if config else None


# ------------------------------------------------------------------- status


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
    """A short "Chrome on Windows" from a User-Agent, or "" when it is not worth guessing."""
    return parse_user_agent(user_agent).label


def _principal_summary(session: Session, principal: Principal) -> dict | None:
    if principal.kind != "user" or principal.user_id is None:
        return None
    user = session.get(User, principal.user_id)
    if user is None:
        return None
    return users.summarise(session, user)


def status(
    session: Session,
    *,
    token: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
    pending_id: str | None = None,
) -> dict:
    """Two different facts, deliberately separate — and now a third: *who*.

    ``unlocked`` — this *process* holds the data key, so it can decrypt.
    ``authenticated`` — this *browser* holds a live session, so it may act.
    ``user`` — the person that session belongs to, or ``None`` for a passphrase-only one.

    Autounlock (development) makes the first true without the second, and the UI must
    follow the second: otherwise it renders a working app in which every call 401s.
    """
    flush_closures(session)
    label, _local = _classify_ip(client_ip)
    # Asking is not acting: the shell's thirty-second poll must not keep a session alive.
    principal = principal_for(token, session, slide=False)
    authenticated = principal is not None
    have_users = users_exist(session)
    pending = pending_login_valid(pending_id)

    if have_users:
        twofa_required = pending and not authenticated
    else:
        enrolled = twofa_enrolled(session)
        # The vault is open, a second factor is set, and this browser has not passed it yet:
        # the passphrase step is done and the code step is what remains.
        twofa_required = enrolled and secret_box.unlocked and not authenticated

    return {
        "initialised": is_initialised(session),
        "unlocked": secret_box.unlocked,
        "authenticated": authenticated,
        "role": principal.role if principal else (LEGACY_ROLE if not have_users else ""),
        "sessions": len(_tokens),
        "twofa_enrolled": (
            twofa_enrolled(session)
            if not have_users
            else bool(principal and _user_has_twofa(session, principal))
        ),
        "twofa_required": twofa_required,
        "twofa_pending_id": pending_id if pending and not authenticated else None,
        "users_exist": have_users,
        "login_required": have_users and not authenticated and not twofa_required,
        "claim_required": not have_users,
        "user": _principal_summary(session, principal) if principal else None,
        "client_ip": client_ip,
        "client_label": label,
        "device": _describe_device(user_agent),
    }


def _user_has_twofa(session: Session, principal: Principal) -> bool:
    if principal.user_id is None:
        return False
    user = session.get(User, principal.user_id)
    return bool(user and user.twofa_enc is not None)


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
    _pending_logins.clear()
    _failures.clear()
    _lockouts.clear()
    _closures.clear()
    _failed_attempts = 0
    _failed_2fa = 0
    secret_box.lock()


def all_tokens() -> list[str]:
    return list(_tokens)


def _unexpired(session_token: str) -> bool:  # pragma: no cover - helper for tests
    entry = _tokens.get(session_token)
    return bool(entry and entry.expires_at > utcnow())


def issue_token_for_tests(user: User | None = None) -> str:  # pragma: no cover - test helper
    return _issue_token(user=user)


def select_setting(session: Session, key: str) -> SettingRow | None:
    return session.scalar(select(SettingRow).where(SettingRow.key == key))
