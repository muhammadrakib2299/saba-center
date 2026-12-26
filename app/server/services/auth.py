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
import contextlib
import dataclasses
import hashlib
import hmac
import re
import secrets as pysecrets
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import schema
from ..config import get_settings
from ..domain.errors import AppError, ConflictError, LockedError, ValidationError
from ..domain.states import LoginStatus, UserRole
from ..domain.user_agents import parse_user_agent
from ..infra import center as gateway
from ..infra import installation_key
from ..infra.db import get_engine, iso_millis, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SettingRow, User
from ..infra.secrets import (
    SETTINGS_KEY,
    PreparedCopy,
    WrappedKey,
    create_wrapped_key,
    new_recovery_key,
    passphrase_candidates,
    secret_box,
    under_a_new_passphrase,
    unwrap_key,
    unwrap_with_anything,
    with_recovery_wrap,
)
from . import (
    app_settings,
    audit,
    backup,
    center,
    installation_vault,
    kept_sign_ins,
    local_mode,
    login_history,
    passwords,
    permissions,
    server_vault,
    users,
    vault_keys,
)

log = get_logger("auth")

MAX_FAILED_UNLOCKS = 5

#: What the vault step says to an answer that opened nothing (the vault review's A7). Its field
#: asks for the recovery key or the password the person had before, and either may be what was
#: typed; the sentence it showed named only a key, and called it the vault key.
NOT_THE_KEY = (
    "That is not the recovery key, or the password you had before. Check for a stray "
    "character — surrounding spaces are ignored, but anything else counts."
)


class _TooManyUnlocks(LockedError):
    """The blunt limit on wrong recovery keys, reached: every answer is refused with this until
    the app starts again. A kind of its own, so the vault step can tell it from a wrong one."""


#: Wrong PINs a locked screen tolerates before the session ends and the full sign-in is the
#: only way back. A phone's rule, and the right one: a four-digit secret cannot be allowed
#: unlimited guesses, and locking the *account* over it would punish the person who owns the
#: desk for the passer-by who sat at it.
MAX_FAILED_PIN = 5

#: The settings row that holds the installation-wide sealed second factor — the one that
#: existed before people did. Its *presence* means enrolled; its contents are only readable
#: once the vault is unlocked. It is moved onto the first owner when the installation is
#: claimed, and from then on every second factor lives on a user row.
TWOFA_KEY = "twofa"

#: The settings row that stands for a recovery key nobody has said is saved (**D244**): when
#: the vault's newest key was made, and nothing else. The key itself is kept nowhere (D112), so
#: a window that closed before *I saved it somewhere safe* took it for good; this is how the
#: next sign-in knows to ask. Written with the key, taken away when an owner says it is saved.
UNSAVED_KEY = "vault.recovery_key_unsaved"

#: How long a sign-in that has passed the password may wait for what it still owes: the vault
#: step, the only thing that waits since the code moved onto the form (D207). It was five
#: minutes, the time a code takes, and the vault step's answer is the recovery key: thirty
#: characters fetched from wherever the person keeps it, a drawer, a USB stick, a file opened in
#: Notepad. Five minutes on, the step dropped back to the sign-in form with nothing said, and the
#: password and a new code were owed again (the vault review's A8). What waits is a proven
#: sign-in this process holds, never the password, and a wrong answer is counted against the
#: name however long it has waited.
PENDING_LOGIN_TTL = timedelta(minutes=30)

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


class CodeRefusedError(AppError):
    """The authenticator code was wrong or already used: the password was right (**D115**)."""

    code = "auth.code_invalid"
    http_status = 401
    title = "Wrong code"


class CenterRefusedError(AppError):
    """Saba Center said no for a reason that is not a wrong password or code: the account is
    suspended or has no authenticator. Its words are shown."""

    code = "auth.center_refused"
    http_status = 403
    title = "Sign-in refused"


class NotSwitchedOnError(AppError):
    """Saba Center said this account may not use this app: its team manager has not switched it
    on. The website reads the switch only once the code is proven, so this comes after a right
    code, and a code of its own is what lets the screen say it as that rather than as a wrong
    code to be typed again (the sign-in review's SI2, **D246**)."""

    code = "auth.not_switched_on"
    http_status = 403
    title = "Not switched on"


class InstallationRevokedError(AppError):
    """Saba Center refused this installation's key for good: the Admin Portal revoked this
    computer for the account signing in (the website's HB-14). The key has been set aside and a
    new one made, so the next sign-in registers this PC as a new computer, which is what the
    website's own sentence asks for (the sign-in review's SI5, **D246**)."""

    code = "auth.installation_revoked"
    http_status = 403
    title = "This PC was revoked"


#: What a person on a revoked PC is told, on the code screen, where a form sign-in meets it.
INSTALLATION_REVOKED = (
    "This PC's access to Saba Center was revoked on sabamobela.com, so it has been set up as a "
    "new computer. Enter a new code to sign in on it."
)


#: What a person whose switch is off is told: where the switch is, by the name the Admin
#: Portal's own menu gives it (the sign-in review's SI8). The gateway's sentence said *Team
#: Management*, which no page there is called. Its second sentence is the sign-in screen's foot
#: word for word (``ACCESS_SWITCH`` in ``gateFace.ts``), which a test holds.
NOT_SWITCHED_ON = (
    "This account is not switched on for Saba Center. A team manager switches Saba Center on "
    "for you in the Admin Portal, under Users & permissions."
)


class CenterUnavailableError(AppError):
    """Saba Center could not be reached, and this sign-in cannot happen without it."""

    code = "auth.center_unreachable"
    http_status = 503
    title = "The sign-in server cannot be reached"


class KeptSignInEnded(AppError):
    """A kept sign-in that cannot bring anybody back (**D208**): it ran out, was ended from
    somewhere else, or the sign-in server no longer allows it. The way in is the form again."""

    code = "auth.kept_sign_in_ended"
    http_status = 401
    title = "Sign in again"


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
    screen_locked: bool = False
    """This session's screen is covered. Every route but the three that undo it is refused."""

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
    locked_at: datetime | None = None
    """When this session's screen was covered, or ``None`` while it is in use (**D80**).

    On the token rather than in the browser, because a lock a reload defeats is not a lock.
    In memory with the rest of the session: a restart signs everyone out anyway, so there is
    nothing here worth persisting."""
    pin_attempts: int = 0
    offline: bool = False
    """Signed in without Saba Center, on the password this PC last saw it accept (**D115**).
    Becomes ``False`` the first time the gateway answers for this person again."""


@dataclass
class _PendingLogin:
    """A sign-in that has passed the password and still owes something.

    ``stage`` says what. ``vault`` — the password was right and the vault is shut, so the
    passphrase is owed next (§216). ``twofa`` — everything but the code is done. The password
    is *not* kept: proving it once is what this record stands for, and the step that follows
    has its own secret to get right.

    ``prepared`` is the one exception, and it is not the password either: at a ``vault``
    stage for a person whose copy of the vault's key is missing or behind, the password is
    run through the KDF for that copy while it is in hand, so the copy can be sealed once the
    recovery key has opened the vault (**D112**). After that, the password alone opens it.
    """

    user_id: int
    identifier: str
    ip: str
    user_agent: str
    stage: str = "twofa"
    created_at: datetime = field(default_factory=utcnow)
    attempts: int = 0
    prepared: PreparedCopy | None = None
    tokens: gateway.Tokens | None = None
    """Saba Center's tokens, held in memory until the vault opens and they can be sealed."""
    offline: bool = False
    remember: bool = False
    """*Keep me signed in* was ticked on the form (**D208**): asked again once the vault is
    open, which is the first moment a kept sign-in can be made."""


@dataclass(frozen=True, slots=True)
class LoginResult:
    token: str | None
    pending_id: str | None
    user: User | None
    #: What is still owed. ``vault`` or ``twofa``, with a pending id. ``code`` (**D207**), with
    #: neither a token nor a pending id: the password was sent alone, and the authenticator
    #: code is what the form asks for next. ``None`` with a token.
    stage: str | None = None
    #: The vault's recovery key, when this sign-in made the vault (the first on this PC).
    recovery_key: str | None = None
    #: When that key was made: what the screen showing it sends back to say it is saved
    #: (:func:`recovery_key_saved`).
    recovery_key_made_at: datetime | None = None
    #: At the ``code`` stage: whether the sign-in server said the password is right. ``False``
    #: only for a server from before D207, which checks nothing until it has all three.
    password_checked: bool = False
    #: The token of a kept sign-in this sign-in made (**D208**), for the route to put in its
    #: cookie. In this answer once and kept nowhere here but as a hash.
    kept_token: str | None = None


_tokens: dict[str, _SessionToken] = {}
_failed_attempts = 0

#: Sign-ins that have passed the password and are waiting for a code.
_pending_logins: dict[str, _PendingLogin] = {}

#: How long a browser sent to the sign-in server for a hand-off has to come back (**D128**).
HANDOFF_TTL = timedelta(minutes=5)

#: How many hand-offs may be waiting at once. Anybody at the public address may start one, so
#: the number is capped and the oldest give way: what an attacker can spend is this many small
#: records, and what they can cost somebody is having to press *Continue* again.
MAX_WAITING_HANDOFFS = 256

#: What a hand-off is written down under when nobody has been named yet: a way back with no
#: state, or a code the sign-in server refused.
HANDOFF_IDENTIFIER = "(one sign-in)"


@dataclass
class _Handoff:
    """A browser that was sent away to be vouched for, and what will prove the way back.

    Kept against the ``state`` the browser carries in a cookie. The verifier is the half of
    the proof that never leaves this process: the sign-in server was sent only its hash, and a
    code is exchanged only by whoever can show what hashes to it (PKCE).
    """

    verifier: str
    created_at: datetime = field(default_factory=utcnow)


_handoffs: dict[str, _Handoff] = {}

#: How long a sign-in through this PC's own browser may take to come back (**D210**). The
#: website holds its half of it for ten minutes; this outlives that, so a person who pressed
#: *Allow* at the last moment is not turned away here.
DEVICE_SIGN_IN_TTL = timedelta(minutes=15)


@dataclass
class _DeviceSignIn:
    """A sign-in through this PC's own browser, from the window's click to the window's claim.

    Kept against the ``state`` the browser carries there and back. The verifier never leaves
    this process, and is taken — the state spent — the moment the browser comes back, whatever
    follows. The outcome is then written here for the window to read: a session for it to
    claim, or the gate's reason the sign-in ended at. Never a cookie in the browser that came
    back, which is not the app's window.
    """

    verifier: str | None
    redirect_uri: str
    keep: bool
    window_secret: str
    created_at: datetime
    status: Literal["waiting", "completed", "failed"] = "waiting"
    reason: str | None = None
    token: str | None = None
    kept_token: str | None = None


_device_sign_ins: dict[str, _DeviceSignIn] = {}

#: The window's questions and the browser's way back arrive on different threads, and each of
#: them reads and writes an entry: one lock, so a state is spent once and a session claimed
#: once.
_device_sign_ins_lock = threading.Lock()

#: Brute-force accounting: recent failures per ``id:<identifier>`` and ``ip:<address>``, and
#: the moment each key is refused until. A user's own lockout is also written to the row so
#: it survives a restart.
_failures: dict[str, deque[datetime]] = {}
_lockouts: dict[str, datetime] = {}

#: Sessions that ended without a database session to hand — an expiry noticed inside a
#: request that has none — waiting to be stamped onto their ``login_events`` row.
_closures: list[tuple[str, str]] = []

#: Sign-ins kept for a sign-in through the browser that nobody claimed (D210), waiting, as
#: ``_closures`` do, for a database session to be ended with.
_unclaimed_kept: list[str] = []
#: People whose sign-in through the browser was never claimed: ended at the sign-in server
#: by :func:`flush_closures` when nobody of theirs is left here (D218).
_unclaimed_people: list[int] = []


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
    # A sign-in through the browser left unclaimed too long holds a session nobody will ever
    # use (D210). It goes first, so that it is never what keeps the vault open.
    _sweep_device_sign_ins()
    if not _tokens:
        # An unattended unlocked app is an unattended vault: with the last session gone the
        # key goes too, and the next person in supplies the passphrase.
        secret_box.lock()


def flush_closures(session: Session) -> None:
    """Write down every session that ended since the last chance to, and end every sign-in kept
    for a sign-in through the browser that nobody claimed (D210) -- and, for its person, when
    nobody of theirs is signed in here any more, this PC's session at the sign-in server and
    every kept sign-in, as a sign-out does (D218). Cheap when empty."""
    while _unclaimed_people:
        user_id = _unclaimed_people.pop()
        if not any(entry.user_id == user_id for entry in _tokens.values()):
            _end_at_center(session, user_id)
            kept_sign_ins.forget_person(session, user_id, reason="logout")
    while _closures:
        session_id, reason = _closures.pop()
        login_history.close(session, session_id, reason=reason)
    while _unclaimed_kept:
        kept_sign_ins.forget(session, _unclaimed_kept.pop(), reason="not_claimed")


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
        # And nothing kept brings them back (D208): a sign-in kept for somebody switched off
        # is refused when it is tried, and removed here so that it is not there to try.
        if entry.user_id is not None:
            kept_sign_ins.forget_person(session, entry.user_id)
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
        screen_locked=entry.locked_at is not None,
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


def end_everywhere(
    session: Session,
    user_id: int,
    *,
    reason: str = "revoked",
    except_token: str | None = None,
    except_kept: str | None = None,
) -> int:
    """End a person's sessions **and** the sign-ins kept for them (**D208**) — all of them, or
    all but the one asking. Returns how many sessions ended.

    What every place that takes somebody's access away calls: *sign out everywhere else*, a
    deactivation, a deletion, the sign-in server's *no*. Ending the sessions alone would leave
    a cookie on this PC that a PIN turns back into one.
    """
    ended = revoke_sessions(user_id, except_token=except_token, reason=reason)
    kept_sign_ins.forget_person(session, user_id, except_token=except_kept, reason=reason)
    return ended


def signed_in_people() -> set[int]:
    """Everybody holding a live session in this process.

    A sign-in through the browser left unclaimed too long is ended first (D210): its session is
    nobody's, and the keepalive that asks this every few minutes must not keep it going."""
    _sweep_device_sign_ins()
    return {entry.user_id for entry in _tokens.values() if entry.user_id is not None}


def mark_offline(user_id: int, offline: bool) -> None:
    """Saba Center stopped — or started — answering for this person: their sessions say so."""
    for entry in _tokens.values():
        if entry.user_id == user_id:
            entry.offline = offline


def _end_at_center(session: Session, user_id: int) -> None:
    """The person's last session here is ending: end this PC's session at Saba Center too, and
    keep nothing of it. Best effort — a sign-out never waits on, or fails for, the network."""
    user = session.get(User, user_id)
    if user is None or (user.center_refresh_enc is None and center.access_token(user_id) is None):
        return
    try:
        access = center.access_token(user_id)
        if access is None:
            refresh = center.refresh_token(user)
            if refresh is not None:
                access = gateway.refresh(refresh).access_token
        if access is not None:
            gateway.sign_out(access)
    except (gateway.CenterUnreachable, gateway.CenterRefusal) as exc:
        log.info("auth.center_sign_out_skipped", reason=type(exc).__name__)
    center.forget(user)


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


#: On a server, how many times the per-name limit one **address** may fail before it is
#: stopped itself (**D125**). More than one name's worth, because an office or a phone
#: network is many people behind one address; far fewer than a guesser needs.
ADDRESS_FAILURES_FACTOR = 4


def _address_key(ip: str) -> str | None:
    """The bucket a caller's address is counted in — on a server only. On a PC every request
    is this machine, and counting per address shut the operator out of their own app (see
    :func:`_record_failure`)."""
    if not ip or not get_settings().server_mode:
        return None
    return f"ip:{ip}"


def _note_failure(key: str, *, factor: int = 1) -> datetime | None:
    """Count one failure; returns the lockout moment if this one crossed the line."""
    limit, window = _limits()
    limit *= factor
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


def is_initialised(session: Session) -> bool:
    return session.get(SettingRow, SETTINGS_KEY) is not None


def users_exist(session: Session) -> bool:
    return users.count_users(session) > 0


def setup(session: Session, passphrase: str) -> None:
    passphrase = (passphrase or "").strip()
    if is_initialised(session):
        raise ConflictError("This vault already has a key.")
    if len(passphrase) < 8:
        raise LockedError("Choose a vault key of at least 8 characters.")

    wrapped, dek = create_wrapped_key(passphrase)
    session.add(SettingRow(key=SETTINGS_KEY, value=wrapped.to_dict(), updated_by="operator"))
    secret_box.unlock(dek)
    audit.record(session, action="vault.initialised", entity_type="vault", entity_id="local")


def create_vault(session: Session) -> str:
    """First run with no vault key to choose (**D112**): make the vault and its recovery key.

    The recovery key is the vault's passphrase, made here rather than chosen, and handed back
    to be shown **once**. Nothing keeps it in the clear. It is asked for only when no password
    can open the vault — a forgotten password, one reset from a terminal, a backup opened with
    nobody's password at hand. In the ordinary way of things each person's own password opens
    the vault, through their copy of its key (``services/vault_keys``), and that copy is made
    the moment the owner is.
    """
    if is_initialised(session):
        raise ConflictError("This installation is already set up. Sign in instead.")
    recovery_key = new_recovery_key()
    wrapped, dek = create_wrapped_key(recovery_key)
    session.add(SettingRow(key=SETTINGS_KEY, value=wrapped.to_dict(), updated_by="operator"))
    secret_box.unlock(dek)
    _unsaved_from_now(session)
    audit.record(
        session,
        action="vault.initialised",
        entity_type="vault",
        entity_id="local",
        after={"key": "recovery key, made by the app"},
    )
    return recovery_key


@dataclass(frozen=True, slots=True)
class NewRecoveryKey:
    """A new recovery key, shown once, and what it retired on this PC (D127, D245)."""

    key: str
    backups: backup.Rewrapped
    """The key files of the backups written before it, brought under it (the vault review's
    A3), and where that could not be done."""
    made_at: datetime
    """When it was made: what the dialog showing it sends back to say it is saved, and what
    its file and printout say (:func:`recovery_key_saved`)."""
    old_row_wiped: bool = True
    """Whether the database file was rebuilt without the retired key's row
    (:func:`_wipe_the_old_row`)."""


def replace_recovery_key(session: Session, user: User) -> NewRecoveryKey:
    """A new recovery key for a vault that stays (**D127**). Returned to be shown **once**.

    The recovery key is shown once, to whoever makes the vault, and nothing keeps it — so it
    is lost like anything shown once, or seen by the wrong eyes. This wraps the vault's key
    under a new one **in place of** the old (`secrets.under_a_new_passphrase`: both halves),
    from the key in memory. The vault's own key does not change and neither does anybody's
    copy of it: every password that opened the vault still does.

    The route decides *who*: an owner, a person and not a program, with their own password in
    the request. What is decided here is whether it can be done at all.

    **It is not a new vault.** The key inside is the same, so a copy of the wrapped key from
    before still opens with the recovery key from before, and what it yields decrypts today's
    data. **On this PC none is left** (the vault review's A3, D245): once the new key is saved,
    every key file in the backup folders is brought under it
    (`backup.rewrap_key_files`), and the database file is rebuilt so the row as it stood is not
    in it either (:func:`_wipe_the_old_row`). A copy taken off the PC before is out of reach,
    and that is the limit of this for a key that leaked *together with* such a copy (D127).
    """
    if not secret_box.unlocked:
        # No session should be standing over a shut vault. If one is, it is told so rather
        # than handed a key that was never wrapped around anything.
        raise VaultLockedError(
            "The vault is shut, so its key cannot be wrapped under a new recovery key. "
            "Sign in again first."
        )
    if (get_settings().passphrase or "").strip():
        raise ConflictError(
            "This installation opens its vault with TGSELL_PASSPHRASE from its environment. "
            "A new recovery key would stop its next start: take that setting out first."
        )
    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        raise ConflictError("This installation has no vault yet. The first sign-in makes it.")

    recovery_key = new_recovery_key()
    # The halves the key being retired opens: a copy an update kept is brought under the new key
    # only while it holds these, so another installation's copy is never written over.
    before = {name: row.value[name] for name in backup.RECOVERY_KEY_HALVES if name in row.value}
    row.value = under_a_new_passphrase(
        WrappedKey.from_dict(row.value), secret_box.key_to_wrap(), recovery_key
    ).to_dict()
    row.updated_by = user.username[:80]
    # Shown once in a dialog that can close or crash before *I have saved it*, and the one
    # before already opens nothing: unsaved until somebody says otherwise, as the first is.
    made_at = _unsaved_from_now(session)
    # That it was done, and by whom. Never the key — the new one or the one before.
    audit.record(
        session,
        action="vault.recovery_key_replaced",
        actor=user.username,
        entity_type="vault",
        entity_id="local",
        note="a new recovery key was made; the one before opens nothing here now",
    )
    log.info("vault.recovery_key_replaced", by=user.username)
    # Saved before anything else is touched: the key files are brought under the key in this
    # row, and a row that then failed to commit would leave them under a key nobody was shown.
    session.commit()
    backups = _rewrap_the_backups(row.value, before)
    # From here on nothing may cost the person their key: it is in the row and in every key file,
    # and this answer is the one place it is ever shown. A *database is locked* on the line about
    # the backups was a 500, and the vault's only recovery key was gone (``todo.md`` §27).
    try:
        audit.record(
            session,
            action="vault.backup_keys_rewrapped",
            actor=user.username,
            entity_type="vault",
            entity_id="local",
            after={
                "rewrapped": backups.rewrapped,
                "left": list(backups.left),
                # Another installation's key files in these folders, left as they were.
                **({"not_ours": list(backups.not_ours)} if backups.not_ours else {}),
            },
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        log.error("vault.backup_keys_not_recorded", reason=type(exc).__name__)
    wiped = _wipe_the_old_row()
    return NewRecoveryKey(key=recovery_key, backups=backups, made_at=made_at, old_row_wiped=wiped)


def _rewrap_the_backups(wrapped: dict, before: dict) -> backup.Rewrapped:
    """The backups' key files under the new key, never at the cost of the key itself: it has been
    made and saved, and the answer that carries it is the only place it will ever be.

    And the copy an update keeps of the database (D241), which holds the vault's row as it was,
    and whether its key was said saved: a copy proved this vault's (it holds ``before``, the halves
    the retired key opens, or one of its owners' wraps) is brought under the new key with the live
    record of it (``schema.rewrap_the_copies``); one nothing proves is named, never written over.
    A copy brought under it is not a backup and is not counted as one, and a copy that could not
    be is named with what is left, so the screen does not say the old key opens nothing here when
    it still opens that."""
    try:
        backups = backup.rewrap_key_files(dict(wrapped))
    except Exception as exc:
        log.error("vault.backup_keys_not_rewrapped", reason=type(exc).__name__)
        backups = backup.Rewrapped(left=("the backup folder",))
    halves = {name: wrapped[name] for name in backup.RECOVERY_KEY_HALVES if name in wrapped}
    try:
        copies, copies_left = schema.rewrap_the_copies(
            SETTINGS_KEY, halves, before, people=wrapped.get("people"), carried=(UNSAVED_KEY,)
        )
    except Exception as exc:
        log.error("vault.update_copy_not_rewrapped", reason=type(exc).__name__)
        copies, copies_left = 0, ("the copy kept before the last update",)
    if copies:
        log.info("vault.update_copy_rewrapped", copies=copies)
    if not copies_left:
        return backups
    return dataclasses.replace(backups, left=(*backups.left, *copies_left))


def _wipe_the_old_row() -> bool:
    """Rebuild the database file, so the vault's row as it stood before is not in it (A3).

    SQLite leaves a row it rewrites in the file's free space, and the vault's row is rewritten
    at every copy a person's sign-in makes: older versions of it, each with the recovery key's
    halves from before, were still there to be read out of the file with the right tool, and
    with the old key they open as any key file does. ``secure_delete`` would clear only what the
    new key's own write freed; ``VACUUM`` writes the whole file anew, and the checkpoint that
    follows copies it into place, over the old pages. Best effort, and bounded: a writer that
    holds the database longer than two seconds, or a read that began before and still needs
    the old pages, leaves it for SQLite's own checkpoints to finish, and it is logged. The
    database is small and the new key is a rare act; the person waits a moment, never a
    failure.

    ``False`` when the old pages may still be in the file, which the screen then says: the old
    key opens nothing the app uses, but the row it opened is there for the right tool. A read
    that held the checkpoint up was logged and answered ``True`` (the security audit of
    2026-12-26): the rebuilt file was in the log beside it, and the old one still in place.
    """
    try:
        with get_engine().connect() as connection:
            waited = connection.exec_driver_sql("PRAGMA busy_timeout").scalar()
            connection.exec_driver_sql("PRAGMA busy_timeout=2000")
            try:
                connection.exec_driver_sql("VACUUM")
                busy, _frames, _copied = connection.exec_driver_sql(
                    "PRAGMA wal_checkpoint(TRUNCATE)"
                ).one()
            finally:
                connection.exec_driver_sql(f"PRAGMA busy_timeout={int(waited or 0)}")
    except Exception as exc:
        log.warning("vault.old_row_not_wiped", reason=type(exc).__name__)
        return False
    if busy:
        log.warning("vault.old_row_not_wiped", reason="a read still held the old pages")
    return not busy


def _unsaved_from_now(session: Session) -> datetime:
    """Write down that the recovery key made a moment ago has not been said saved (**D244**),
    and return the moment, as it is written.

    The moment and nothing else: the key is in its one answer, and the screen showing it is
    the only other place it ever is. A newer key moves the moment on, since the older one no
    longer opens anything and nobody needs to be asked about it. The moment also names the key:
    the answer that carries a key carries it, and *saved* is said of the key made then
    (:func:`recovery_key_saved`).
    """
    stamp = iso_millis(utcnow())
    made_at = {"made_at": stamp}
    row = session.get(SettingRow, UNSAVED_KEY)
    if row is None:
        session.add(SettingRow(key=UNSAVED_KEY, value=made_at, updated_by="vault"))
    else:
        row.value = made_at
    return datetime.fromisoformat(stamp)


def recovery_key_unsaved(session: Session) -> datetime | None:
    """When the vault's newest recovery key was made, while nobody has said it is saved
    (**D244**). ``None`` once somebody has, and for a vault made before this was written
    down: whether its key was saved cannot be known now, and asking would be a false alarm."""
    row = session.get(SettingRow, UNSAVED_KEY)
    if row is None:
        return None
    value = row.value if isinstance(row.value, dict) else {}
    try:
        return datetime.fromisoformat(str(value["made_at"]))
    except (KeyError, ValueError):
        # Edited by hand and lost its moment: still a key nobody has said is saved, made no
        # later than the row was written.
        return row.updated_at


#: The code of a *saved* said of a key that is no longer the newest.
KEY_REPLACED = "vault.recovery_key_replaced"


def _the_key_is_in_hand(session: Session, user: User, *, made_at: datetime | None) -> None:
    """The recovery key has just opened the vault, so whoever typed it has it: nothing is asked
    about it any more (**D244**). The next screen told them it was *not marked saved, and is not
    shown again*, and offered to make another in its place (``todo.md`` §27).

    **Said of the key that was typed**, which is the one made at ``made_at``: what
    :func:`recovery_key_unsaved` answered before the key was checked. Checking takes a moment,
    and a new key made in another window in that moment is one nobody has said is saved (the
    security audit of 2026-12-26). Read afresh, or this session answers what it read before."""
    row = session.get(SettingRow, UNSAVED_KEY, populate_existing=True)
    if row is None or recovery_key_unsaved(session) != made_at:
        return
    session.delete(row)
    audit.record(
        session,
        action="vault.recovery_key_saved",
        actor=user.username,
        entity_type="vault",
        entity_id="local",
        note="the recovery key opened the vault, so it is kept somewhere",
    )


def recovery_key_saved(session: Session, user: User, made_at: datetime) -> bool:
    """An owner says the recovery key made at ``made_at`` is saved (**D244**): nothing is asked
    about it any more. Their word, as the box they tick on the screen always was — the server
    cannot check where a key went. ``False``, and nothing written, when nothing was waiting.

    **Said of one key, the one the screen shows** (the second review of the vault work). The
    question used to be taken away whatever key it stood for, so a *Continue* on a first-run
    screen left open in one tab, a second session, or the gate's *I saved that one* pressed while
    *Make a new recovery key* was still answering, marked a newer key nobody had seen as saved: a
    vault whose live key nobody held, and nothing asking again. A key that is no longer the
    newest is refused with :data:`KEY_REPLACED`, and the screen says the key it shows has been
    replaced.
    """
    row = session.get(SettingRow, UNSAVED_KEY)
    if row is None:
        return False
    newest = recovery_key_unsaved(session)
    # Compared as written down: the same instant reads the same however it came.
    if newest is None or iso_millis(newest) != iso_millis(made_at):
        raise ConflictError(
            "A newer recovery key has been made since this one was shown, so this one no longer "
            "opens the vault, and the newer one has not been said saved.",
            code=KEY_REPLACED,
        )
    session.delete(row)
    audit.record(
        session,
        action="vault.recovery_key_saved",
        actor=user.username,
        entity_type="vault",
        entity_id="local",
        note="the owner said the newest recovery key is saved",
    )
    log.info("vault.recovery_key_saved", by=user.username)
    return True


def _verify_passphrase(session: Session, passphrase: str) -> None:
    """Is this the key, without touching what the process holds?

    Unwrapping is the only way to know, and it is pure: the derived key is dropped here. Used
    by the vault screen when the vault turns out to be open already — see
    :func:`open_vault_for_login`. Raises :class:`LockedError` exactly as opening it would.
    """
    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        raise LockedError("This vault has no key yet. Set one first.")
    _unwrap_typed(WrappedKey.from_dict(row.value), passphrase)


def _unwrap_typed(wrapped: WrappedKey, typed: str) -> tuple[bytes, str]:
    """The key, and the passphrase that opened it: as typed, or — for a recovery key read off
    paper — in the form it was made in (``secrets.passphrase_candidates``)."""
    candidates = passphrase_candidates(typed) or [""]
    for candidate in candidates[:-1]:
        try:
            return unwrap_key(wrapped, candidate), candidate
        except LockedError:
            continue
    return unwrap_key(wrapped, candidates[-1]), candidates[-1]


def _ensure_recovery_wrap(session: Session, row: SettingRow, passphrase: str, dek: bytes) -> None:
    """Give a key minted before the recovery wrap existed its passphrase-only half (**W1**).

    The wrapped key is written beside every backup, so that losing ``app.db`` does not lose
    the key with it. A key with no recovery half opens only where this machine's keyring is,
    and a key file holding one would be no use on the replacement PC it is kept for. The
    passphrase is in hand here and nowhere else, so this is where the half is added.

    It never stands between the operator and the vault: a wrap that could not be made, or did
    not open when tried, is logged and the key is left exactly as it was.
    """
    try:
        healed = with_recovery_wrap(WrappedKey.from_dict(row.value), dek, passphrase)
    except Exception as exc:
        log.error("vault.recovery_wrap_failed", error=str(exc)[:200])
        return
    if healed is None:
        return
    row.value = healed.to_dict()
    audit.record(
        session, action="vault.recovery_wrap_added", entity_type="vault", entity_id="local"
    )
    log.info("vault.recovery_wrap_added")


def _open_vault(session: Session, passphrase: str) -> None:
    """Unwrap the key with the passphrase, counting failures the old blunt way."""
    global _failed_attempts

    passphrase = (passphrase or "").strip()
    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        raise LockedError("This vault has no key yet. Set one first.")
    if _failed_attempts >= MAX_FAILED_UNLOCKS:
        raise _TooManyUnlocks("Too many failed attempts. Restart the app to try again.")

    try:
        dek, passphrase = _unwrap_typed(WrappedKey.from_dict(row.value), passphrase)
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
    _ensure_recovery_wrap(session, row, passphrase, dek)

    # The vault is open from here. Jobs that could do nothing while it was locked become due
    # again now; this is the only moment they can be scheduled into a process able to decrypt
    # anything.
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)


def _open_with_key(session: Session, dek: bytes, *, actor: str, how: str = "password") -> None:
    """The vault, opened by a person's own password through their copy of its key (D112) — or,
    ``how="kept_sign_in"``, by the copy a sign-in they asked to be kept left on this PC (D208)."""
    secret_box.unlock(dek)
    audit.record(
        session,
        action="vault.unlocked",
        actor=actor,
        entity_type="vault",
        entity_id="local",
        after={"with": how},
    )
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)


def unlock_with_any(session: Session, secret: str) -> None:
    """The vault, opened by the recovery key or by the password of anyone who holds a copy.

    For the command line, which cannot ask whose password it is being given. Counted against
    the same blunt limit as a wrong vault key.
    """
    global _failed_attempts

    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        raise LockedError("This vault has no key yet. Set one first.")
    if _failed_attempts >= MAX_FAILED_UNLOCKS:
        raise _TooManyUnlocks("Too many failed attempts. Restart the app to try again.")
    try:
        dek = unwrap_with_anything(WrappedKey.from_dict(row.value), secret)
    except LockedError:
        _failed_attempts += 1
        audit.record(
            session,
            action="vault.unlock_failed",
            entity_type="vault",
            entity_id="local",
            after={"attempt": _failed_attempts},
        )
        session.commit()  # the caller ends in an error, and its transaction with it
        raise
    _failed_attempts = 0
    secret_box.unlock(dek)
    audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)


def unlock(
    session: Session, passphrase: str, *, client_ip: str = "", user_agent: str = ""
) -> str | None:
    """Unwrap the key. Returns a session token, or ``None`` when something more is owed.

    With people, the passphrase — the recovery key — opens the vault for the process and issues
    no session at all: a person signs in through Saba Center next (D115). With nobody yet it is
    the whole sign-in of an installation from before people existed, and a legacy session comes
    back. No route calls this since D115; the tests and the command line do.
    """
    _open_vault(session, passphrase)

    if users_exist(session):
        audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
        return None

    audit.record(session, action="vault.unlocked", entity_type="vault", entity_id="local")
    return _issue_token(ip=client_ip, user_agent=user_agent)


# ------------------------------------------------------------------ sign in


def _complete_login(
    session: Session,
    user: User,
    *,
    identifier: str,
    ip: str,
    user_agent: str,
    offline: bool = False,
    via: str | None = None,
) -> str:
    """The password (and the code, if any) passed: write it down and hand back a session.

    A person who has a PIN gets their session **already locked** (§217). The operator asked
    for it and the shape is a phone's: the long credentials prove who you are once, and from
    then on the short one is what stands between the desk and the screen — including the first
    moment after signing in. Somebody with no PIN starts unlocked, because a locked screen
    with no key to it is a bricked session, not a secure one.
    """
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
        after={
            "ip": ip,
            "device": parse_user_agent(user_agent).label,
            # How they were vouched for: the form through the sign-in server, the password
            # this PC last saw it accept, a hand-off from the website (**D128**), or this PC
            # itself in local mode (**D261**).
            "via": via or _vouched_for_by(offline),
        },
    )
    # A session is handed out only for a person the database already holds. The route's own
    # commit runs after its answer has left (the framework sends the response, then unwinds the
    # request's dependencies), and the browser's next request reads on a second connection: it
    # could not see somebody made in this very sign-in, took them for deleted and ended the
    # session — and with the last session, the vault (`_principal_from_row`). The first sign-in
    # on a new PC is that case exactly. So everything this sign-in wrote is committed here,
    # before there is a token for anybody to ask about.
    #
    # A server told to open its own vault (D129) keeps its copy of the key current while the
    # vault is open — and every sign-in is a moment it is. Nothing at all on a PC.
    server_vault.keep(session)
    # A PC keeps its own: the copy sealed to this installation that lets the next sign-in
    # through the browser open the vault without the password (D210). Nothing at all on a
    # server. Never at this sign-in's cost — a copy not made means the password next time, not
    # a person turned away now — so a failure is logged by its kind, never its words.
    try:
        installation_vault.keep(session)
    except Exception as exc:
        log.warning("auth.installation_copy_not_kept", reason=type(exc).__name__)
    session.commit()
    token = _issue_token(user=user, ip=ip, user_agent=user_agent, session_id=session_id)
    _tokens[token].offline = offline
    # A sign-in ends on the lock screen for a person who has a PIN (§217) -- on a PC. The copy
    # on a server has no screen lock (**D178**, the owner, 2026-11-19: "in this site we don't
    # need the screen lock, keep this in the desktop app"): a PIN somebody chose there before
    # that day is left in the database and asked for by nothing.
    if user.screen_pin_hash and not get_settings().server_mode:
        _tokens[token].locked_at = now
    return token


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
        #
        # That day came (**D125**), and it is still not a boolean: on a server the addresses
        # are other people's, so there — and only there — an address that goes on failing is
        # counted too, with a limit several names wide. A guesser who uses a new name each
        # time locks no name; this is what stops them.
        address = _address_key(ip)
        if address is not None:
            _note_failure(address, factor=ADDRESS_FAILURES_FACTOR)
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
    too_many: str = "failed sign-ins",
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
        f"Too many {too_many}. Try again in {wait} minute{'s' if wait != 1 else ''}."
    )


def prove_password_again(
    session: Session,
    user: User,
    password: str,
    *,
    token: str | None,
    kept_token: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> None:
    """A signed-in person's password, asked for again before something that guards them is
    changed: the screen PIN (D80), a new recovery key (D127). Returns when it is right.

    **Counted as the sign-in form counts it** (the vault review's A10). It was checked and that
    was all: no count, no lockout, no row. The password is asked here because a session found
    unattended must not be able to mint the key to everything (D127), and at exactly such a
    session somebody could try an owner's passwords at *Make a new recovery key* for as long as
    they liked, unseen, and one right guess made a new key and killed the owner's. A wrong one is
    now a ``bad_password`` row in the person's sign-in history, counted against their name with
    the form's own failures: the same limit and the same lockout (``login_max_failures`` in
    ``login_lockout_minutes``), and nothing is tried while the name is locked out.

    **The try that reaches the limit takes the session from whoever is at it.** On a PC, for a
    person with a PIN, the screen is locked, as when they step away: the PIN brings them back,
    and five wrong PINs end it. Anywhere else the session ends, and on a PC this installation's
    copy of the vault's key goes with it, as after five wrong PINs (D218): *Sign in with Saba
    MoBeLa* must not buy the tries back with one click. Nor must this window's kept sign-in
    (``kept_token``, D208), which asks for the password alone and counts its own tries: the last
    session takes it along, and with a second window open it stayed (``todo.md`` §27).
    """
    identifier = (user.email or user.username or "").strip()
    key = f"id:{identifier.lower()}"
    until = _locked_until(key)
    if until is None and user.locked_until and user.locked_until > utcnow():
        until = user.locked_until
    if until is not None:
        _refuse_locked(
            session,
            user=user,
            identifier=identifier,
            until=until,
            ip=client_ip,
            user_agent=user_agent,
            too_many="wrong passwords",
        )
    if passwords.verify_password(user.password_hash, password):
        return
    _record_failure(
        session,
        user=user,
        identifier=identifier,
        reason="bad_password",
        ip=client_ip,
        user_agent=user_agent,
    )
    on_a_pc = not get_settings().server_mode
    locks_the_screen = on_a_pc and has_screen_pin(session, user.id) and (token or "") in _tokens
    if _locked_until(key) is None:
        # Said as the PIN says it: the person who mistyped is warned before the screen goes.
        limit, _window = _limits()
        left = max(1, limit - len(_failures.get(key, ())))
        then = "this screen locks" if locks_the_screen else "this session ends"
        raise AuthError(
            f"That password did not match. {left} {'try' if left == 1 else 'tries'} left "
            f"before {then}."
        )
    if locks_the_screen:
        lock_screen(session, token)
        session.commit()  # the request ends in an error, and its transaction with it
        raise AuthError("Too many wrong passwords. The screen is locked: your PIN opens it.")
    if on_a_pc:
        installation_vault.forget(session, reason="password_tries_exhausted")
    kept_sign_ins.forget(session, kept_token, reason="password_tries_exhausted")
    logout(session, token, reason="password_tries_exhausted")
    session.commit()
    raise AuthError("Too many wrong passwords. Sign in again.")


def login(
    session: Session,
    *,
    identifier: str,
    password: str,
    code: str | None = None,
    passphrase: str | None = None,
    remember: bool = False,
    kept_token: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> LoginResult:
    """Email, password and the authenticator code, checked by Saba Center (**D115**).

    Order matters and is deliberate. The local lockout is checked first, so a locked name
    costs nobody a request. Then the gateway, which checks the password, the code and the
    project switch, in that order, and says which failed. Only then this PC: the person's row
    (made, the first time — the first person ever becomes the owner), the vault (made, on a
    PC that has none; opened by the person's own copy of its key), and a session.

    **In two steps, on the form** (**D207**). Sent with no ``code``, the gateway is asked the
    first half: is the password right, and is a code owed? A right password for an account
    with an authenticator comes back as the ``code`` stage — no session, nothing written down,
    nothing counted — and the form asks for the code and sends all three. A wrong password is
    refused there and then, before anybody is asked for a code. Nothing is held here between
    the two: the second request is a whole sign-in, checked whole.

    When the gateway cannot be reached at all, a person who has signed in here through it
    before may still sign in for seven days after it last answered, with the password this
    PC last saw it accept and no code (:func:`_sign_in_offline`). Nobody else may.

    The vault key may still ride along as ``passphrase`` (the CLI and the tests); left out,
    a shut vault this person's copy cannot open is answered with a ``vault``-stage pending id,
    and the recovery key — or their previous password — finishes at
    :func:`open_vault_for_login`.

    ``remember`` is *Keep me signed in* (**D208**): a sign-in the gateway accepted, code and
    all, is kept on this PC and its token handed back for the route's cookie. ``kept_token`` is
    the one this window held before: whoever signs in on the form replaces it, kept or not.
    """
    flush_closures(session)
    identifier = (identifier or "").strip()
    key = identifier.lower()
    code = (code or "").strip()
    if not identifier or not password:
        raise AuthError("Enter your email and your password.")
    if "@" not in identifier:
        raise AuthError("Sign in with the email address of your Saba MoBeLa account.")

    user = users.find_by_identifier(session, identifier)
    until = _locked_until(f"id:{key}")
    if until is None and user is not None and user.locked_until and user.locked_until > utcnow():
        until = user.locked_until
    if until is None:
        # On a server, an address that has been stopped waits too — whoever it now says it is.
        address = _address_key(client_ip)
        until = _locked_until(address) if address is not None else None
    if until is not None:
        _refuse_locked(
            session,
            user=user,
            identifier=identifier,
            until=until,
            ip=client_ip,
            user_agent=user_agent,
        )

    try:
        answer = gateway.sign_in(
            email=identifier,
            password=password,
            code=code,
            device=center.device(session),
        )
    except gateway.CenterUnreachable as exc:
        log.warning("auth.center_unreachable", reason=str(exc)[:200])
        if get_settings().server_mode:
            # The seven offline days are a PC's (D115): it may truly be offline, and whoever
            # is at it is at the operator's desk. A server sits beside the sign-in server, and
            # whoever is at it is the internet — where a password with no authenticator code
            # would be a second, weaker sign-in that opens whenever the first one is restarting
            # (**D125**). So on a server nobody signs in without the sign-in server.
            raise CenterUnavailableError(
                "The sign-in server cannot be reached. Try again in a moment."
            ) from exc
        return _sign_in_offline(
            session,
            user=user,
            identifier=identifier,
            password=password,
            passphrase=passphrase,
            kept_token=kept_token,
            reason=str(exc),
            ip=client_ip,
            user_agent=user_agent,
        )
    except gateway.CenterRefusal as refusal:
        owed = _the_code_is_what_is_owed(refusal) if not code else None
        if owed is not None:
            # A step, not a refusal (D207): nothing is written down for it and nothing is
            # counted, exactly as for a shut vault (§216). Nobody is made here either — a
            # person's row is made by a sign-in the gateway accepted whole.
            return LoginResult(
                token=None, pending_id=None, user=user, stage="code", password_checked=owed
            )
        _refused_by_center(
            session,
            user=user,
            identifier=identifier,
            refusal=refusal,
            code_sent=bool(code),
            ip=client_ip,
            user_agent=user_agent,
        )

    user = _link_member(session, user, answer.member, password, identifier=identifier)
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
        raise AuthError("This account has been switched off on this PC. Ask its owner.")

    recovery_key = None
    recovery_key_made_at = None
    if not is_initialised(session):
        # The first sign-in on this PC makes the vault (D112): its recovery key is shown once,
        # and from here this person's password opens it.
        recovery_key = create_vault(session)
        recovery_key_made_at = recovery_key_unsaved(session)
        vault_keys.write(session, user, password)
    if _open_for(session, user, password=password, passphrase=passphrase) is not None:
        # A step, not a failure: nothing is written down for it (§216).
        return LoginResult(
            token=None,
            pending_id=_begin_pending(
                user,
                identifier=identifier,
                ip=client_ip,
                user_agent=user_agent,
                stage="vault",
                prepared=vault_keys.prepare(user, password),
                tokens=answer.tokens,
                remember=remember,
            ),
            user=user,
            stage="vault",
        )
    center.keep(user, answer.tokens)
    token = _complete_login(
        session, user, identifier=identifier, ip=client_ip, user_agent=user_agent
    )
    return LoginResult(
        token=token,
        pending_id=None,
        user=user,
        recovery_key=recovery_key,
        recovery_key_made_at=recovery_key_made_at,
        kept_token=_keep_if_asked(
            session, user, remember, was=kept_token, ip=client_ip, user_agent=user_agent
        ),
    )


def _the_code_is_what_is_owed(refusal: gateway.CenterRefusal) -> bool | None:
    """For a sign-in sent with no code: is this refusal the gateway saying *the code is next*?

    ``True`` — it is, and the password was right: ``MFA_REQUIRED`` naming ``body.code`` as
    ``code_required`` (**D207**). ``False`` — it is, from a gateway older than that, whose
    validation refuses a body with no code before it looks at anything: the form asks for the
    code all the same, and the password is found right or wrong with it. ``None`` — it is a
    refusal like any other, and is handled as one. An account with **no** authenticator is
    one of those: ``MFA_REQUIRED`` too, naming no field, in the gateway's own words.
    """
    if refusal.code == "MFA_REQUIRED" and refusal.field_reason == gateway.CODE_REQUIRED:
        return True
    if refusal.code == "VALIDATION_FAILED" and refusal.field_reason == gateway.CODE_MISSING:
        return False
    return None


def _vouched_for_by(offline: bool) -> str:
    if offline:
        return "offline"
    return local_mode.VIA if local_mode.active() else "saba_center"


def _keep_if_asked(
    session: Session,
    user: User,
    remember: bool,
    *,
    was: str | None,
    ip: str,
    user_agent: str,
) -> str | None:
    """A sign-in on the form has just ended in a session: settle what this window keeps.

    Whatever it kept before is ended — a new sign-in on the form replaces it, and a person who
    left the box unticked this time is not kept on the strength of last month's tick. Then, if
    they asked, this sign-in is kept and its token handed back (**D208**).
    """
    kept_sign_ins.forget(session, was, reason="replaced")
    if not remember:
        return None
    return kept_sign_ins.keep(session, user, ip=ip, user_agent=user_agent)


def _open_for(session: Session, user: User, *, password: str, passphrase: str | None) -> str | None:
    """Open the vault for a person whose password was just proven, or say what is owed.

    ``None`` when it is open. ``vault`` when it is shut and their copy of its key cannot open
    it — none yet, or one made under a password they have since changed — and no vault key
    came with the request. ``bad_passphrase`` when one came and was wrong (raised).
    """
    if not secret_box.unlocked:
        dek = vault_keys.open_with_password(session, user, password)
        if dek is not None:
            _open_with_key(session, dek, actor=user.username)
            return None
        if server_vault.open_for(session, whom=user.username):
            # The server opened it for somebody the sign-in server has just vouched for
            # (D129). Their password is in hand: from now on it opens the vault itself.
            vault_keys.write(session, user, password)
            return None
        if not (passphrase or "").strip():
            return "vault"
        _open_vault(session, passphrase or "")
        audit.record(
            session,
            action="vault.unlocked",
            actor=user.username,
            entity_type="vault",
            entity_id="local",
        )
        vault_keys.write(session, user, password)
        return None
    if not vault_keys.is_current(session, user):
        # Open already, and this person's copy is missing or older than their password: the
        # key is in memory and the password in hand, the one moment the copy can be made.
        vault_keys.write(session, user, password)
    return None


def _link_member(
    session: Session,
    user: User | None,
    member: gateway.Member,
    password: str,
    *,
    identifier: str,
) -> User:
    """The person Saba Center just signed in, as a row here: found by their address, or made.

    The first person ever linked on this PC becomes its owner; later ones arrive as members
    and are given more here by an owner. The password is kept as a hash, synced to what the
    gateway accepted, so a sign-in without the gateway checks the one this PC last saw work —
    and a changed password makes the person's copy of the vault key *behind*, so the recovery
    key or the previous password opens the vault once and the copy is made again (D112).
    """
    now = utcnow()
    if user is None:
        user = users.create_center_member(
            session,
            email=member.email or identifier,
            password=password,
            full_name=member.display_name,
            role=UserRole.OWNER if _nobody_linked_yet(session) else UserRole.MEMBER,
            via=local_mode.VIA if local_mode.active() else "saba_center",
        )
        _note_account(user, member)
        _clear_failures(f"id:{identifier.strip().lower()}")
        return user
    if not passwords.verify_password(user.password_hash, password):
        user.password_hash = passwords.hash_password(password)
        user.password_changed_at = now
        audit.record(
            session,
            action="auth.password_synced",
            actor=user.username,
            entity_type="user",
            entity_id=user.id,
            note="the password the sign-in server accepted is the one kept here now",
        )
    elif passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(password)
    user.must_change_password = False
    if user.center_linked_at is None:
        user.center_linked_at = now
        audit.record(
            session,
            action="user.linked",
            actor=user.username,
            entity_type="user",
            entity_id=user.id,
            note="signed in through the sign-in server for the first time on this PC",
        )
    if member.display_name and not user.full_name:
        user.full_name = users.normalise_full_name(member.display_name)
    _note_account(user, member)
    return user


def _note_account(user: User, member: gateway.Member) -> None:
    """The person's Saba MoBeLa account id, as the website said it just now (**D254**): kept to
    be shown on My account. A website that sends none leaves what was kept."""
    if member.account_id and user.website_account_id != member.account_id:
        user.website_account_id = member.account_id


def _nobody_linked_yet(session: Session) -> bool:
    """No live person here has come in through the sign-in server yet: the next one made is
    this installation's owner — by the form or by a hand-off from the website alike."""
    return (
        session.scalar(
            select(User.id).where(User.center_linked_at.is_not(None), User.deleted_at.is_(None))
        )
        is None
    )


#: What the gateway's refusals are called here, and whether one counts toward the lockout.
_REFUSALS: dict[str, tuple[str, bool]] = {
    "INVALID_CREDENTIALS": ("bad_password", True),
    "VALIDATION_FAILED": ("bad_code", True),
    "ACCOUNT_SUSPENDED": ("suspended", False),
    "MFA_REQUIRED": ("no_authenticator", False),
    "FORBIDDEN": ("not_switched_on", False),
    "AUTH_THROTTLED": ("center_throttled", False),
    gateway.INSTALLATION_REVOKED: ("installation_revoked", False),
}


def _set_up_as_a_new_computer(session: Session) -> None:
    """The sign-in server revoked this installation's key for good (SI5): set it aside, make a
    new one, and drop the copy of the vault's key sealed with the old one's device secret, which
    nothing opens now. The next sign-in proves the new key, and the website registers this PC
    as a new computer, for the owner and the staff to see. A server has no installation key
    (D128), so nothing is done there. The caller commits."""
    if get_settings().server_mode:
        return
    installation_key.replace(why="revoked")
    installation_vault.forget(session, reason="installation_revoked")
    audit.record(
        session,
        action="installation.key_replaced",
        actor="server",
        entity_type="installation",
        entity_id="local",
        after={"why": "revoked"},
        note="the sign-in server revoked this PC's key; the next sign-in sets it up as a new computer",
    )
    log.warning("auth.installation_revoked")


def _refused_by_center(
    session: Session,
    *,
    user: User | None,
    identifier: str,
    refusal: gateway.CenterRefusal,
    code_sent: bool,
    ip: str,
    user_agent: str,
) -> None:
    """Saba Center said no. Written down, counted where it is a guess, and raised in words."""
    reason, counts = _REFUSALS.get(refusal.code, ("center_refused", False))
    if reason == "not_switched_on" and not code_sent:
        # The website reads the switch only once the code is proven (SI2): before it, a plain
        # *no* is about something else, and is said in the website's own words.
        reason = "center_refused"
    if refusal.code == "VALIDATION_FAILED" and refusal.field_reason is None:
        reason, counts = "center_refused", False
    if gateway.installation_revoked(refusal):
        reason, counts = "installation_revoked", False
    _record_failure(
        session,
        user=user,
        identifier=identifier,
        reason=reason,
        ip=ip,
        user_agent=user_agent,
        count=counts,
    )
    if reason == "bad_password":
        raise AuthError("That email and password do not match.")
    if reason == "bad_code":
        raise CodeRefusedError(
            "That code is not right. Use the newest code from your authenticator."
        )
    if refusal.status == 429:
        wait = max(
            1, (refusal.retry_after or 60) // 60 + (1 if (refusal.retry_after or 60) % 60 else 0)
        )
        raise RateLimitedError(
            f"Too many attempts at the sign-in server. Try again in {wait} minute{'s' if wait != 1 else ''}."
        )
    if refusal.status == 404:
        raise CenterRefusedError(
            "The sign-in server does not know this app yet. Ask the platform's owner."
        )
    if reason == "installation_revoked":
        _set_up_as_a_new_computer(session)
        session.commit()
        raise InstallationRevokedError(INSTALLATION_REVOKED)
    if reason == "not_switched_on":
        raise NotSwitchedOnError(NOT_SWITCHED_ON)
    raise CenterRefusedError(refusal.message)


def _sign_in_offline(
    session: Session,
    *,
    user: User | None,
    identifier: str,
    password: str,
    passphrase: str | None,
    reason: str,
    ip: str,
    user_agent: str,
    kept_token: str | None = None,
) -> LoginResult:
    """The gateway gave no answer: the seven offline days (the operator, 2026-11-12).

    Only for a person who has signed in here through Saba Center before, only until seven
    days after it last answered for them, and only with the password it last accepted. No
    code is possible without the gateway; that is the cost of the rule, and why it ends.

    **Never kept** (**D208**), whatever was ticked: a kept sign-in stands for the password
    *and* the code, and this one gave no code. What the window kept before is ended all the
    same — somebody has signed in on the form.
    """
    deadline = center.offline_until(user) if user is not None else None
    if user is None or deadline is None:
        # "The sign-in server", never "Saba Center": that is this app's own name (D116).
        raise CenterUnavailableError(
            "The sign-in server cannot be reached, and this account has not signed in on this "
            "PC before. Connect to the internet and try again."
        )
    if utcnow() > deadline:
        raise CenterUnavailableError(
            f"The sign-in server cannot be reached, and this PC last reached it for you more "
            f"than {gateway.OFFLINE_DAYS} days ago. Connect to the internet and sign in again."
        )
    if not passwords.verify_password(user.password_hash, password):
        _record_failure(
            session,
            user=user,
            identifier=identifier,
            reason="bad_password",
            ip=ip,
            user_agent=user_agent,
        )
        raise AuthError("That email and password do not match.")
    if not user.active:
        _record_failure(
            session,
            user=user,
            identifier=identifier,
            reason="inactive",
            ip=ip,
            user_agent=user_agent,
            count=False,
        )
        raise AuthError("This account has been switched off on this PC. Ask its owner.")
    log.info("auth.offline_sign_in", user=user.username, reason=reason[:120])
    if _open_for(session, user, password=password, passphrase=passphrase) is not None:
        return LoginResult(
            token=None,
            pending_id=_begin_pending(
                user,
                identifier=identifier,
                ip=ip,
                user_agent=user_agent,
                stage="vault",
                prepared=vault_keys.prepare(user, password),
                offline=True,
            ),
            user=user,
            stage="vault",
        )
    token = _complete_login(
        session, user, identifier=identifier, ip=ip, user_agent=user_agent, offline=True
    )
    _keep_if_asked(session, user, False, was=kept_token, ip=ip, user_agent=user_agent)
    return LoginResult(token=token, pending_id=None, user=user)


def _begin_pending(
    user: User,
    *,
    identifier: str,
    ip: str,
    user_agent: str,
    stage: str,
    prepared: PreparedCopy | None = None,
    tokens: gateway.Tokens | None = None,
    offline: bool = False,
    remember: bool = False,
) -> str:
    """Park a proven sign-in under a fresh opaque id and return it.

    A new id per stage, deliberately: the one handed out after the password is spent the
    moment the passphrase opens the vault, so it cannot be replayed at the code step.
    """
    _expire_pending_logins()
    pending_id = pysecrets.token_urlsafe(16)
    _pending_logins[pending_id] = _PendingLogin(
        user_id=user.id,
        identifier=identifier,
        ip=ip,
        user_agent=user_agent,
        stage=stage,
        prepared=prepared,
        tokens=tokens,
        offline=offline,
        remember=remember,
    )
    return pending_id


def pending_stage(pending_id: str | None) -> str | None:
    """What a waiting sign-in still owes — ``vault``, ``twofa``, or ``None`` if there is none."""
    _expire_pending_logins()
    pending = _pending_logins.get(pending_id or "")
    return pending.stage if pending is not None else None


def pending_until(pending_id: str | None) -> datetime | None:
    """Until when a waiting sign-in waits, so its screen can say so (the vault review's A8)."""
    _expire_pending_logins()
    pending = _pending_logins.get(pending_id or "")
    return pending.created_at + PENDING_LOGIN_TTL if pending is not None else None


def discard_pending_login(pending_id: str | None) -> None:
    """Throw away a half-finished sign-in. *Start over* on the gate, and every sign-out."""
    if pending_id:
        _pending_logins.pop(pending_id, None)


def open_vault_for_login(
    session: Session,
    passphrase: str,
    *,
    pending_id: str | None,
    kept_token: str | None = None,
    client_ip: str = "",
    user_agent: str = "",
) -> LoginResult:
    """The second step of a two-step sign-in: the vault, for a person already proven.

    Reached only with a ``vault``-stage pending id, so the person behind it is known and a
    wrong answer is counted against *their* name. Two answers open it: the vault's recovery
    key, or the password this person had before — their own copy of the key was made under it
    (**D115**: a password changed on Saba MoBeLa leaves the copy behind until this step). Ends
    in a session; the gateway's tokens waiting with the sign-in are sealed once it is open.
    """
    _expire_pending_logins()
    pending = _pending_logins.get(pending_id or "")
    if pending is None or pending.stage != "vault":
        raise ConflictError("That sign-in has expired. Enter your password again.")
    user = session.get(User, pending.user_id)
    if user is None or user.deleted_at is not None or not user.active:
        _pending_logins.pop(pending_id or "", None)
        raise AuthError("This account is no longer available.")

    asked_about = recovery_key_unsaved(session)  # before the check: see `_the_key_is_in_hand`
    try:
        if secret_box.unlocked:
            # Somebody else opened it between the two screens. The answer is still checked —
            # this screen asked for it, and a form that accepts anything because the answer
            # stopped mattering is a form that lies. Verified without side effects.
            if vault_keys.open_with_previous_password(session, user, passphrase) is None:
                _verify_passphrase(session, passphrase)
                _the_key_is_in_hand(session, user, made_at=asked_about)
        else:
            dek = vault_keys.open_with_previous_password(session, user, passphrase)
            if dek is not None:
                _open_with_key(session, dek, actor=user.username)
            else:
                _open_vault(session, passphrase)
                audit.record(
                    session,
                    action="vault.unlocked",
                    actor=user.username,
                    entity_type="vault",
                    entity_id="local",
                )
                _the_key_is_in_hand(session, user, made_at=asked_about)
    except LockedError as refused:
        # Counted against the name, as a wrong key on the old single form was. The pending
        # stays: the person is on the vault screen and retypes it there.
        _record_failure(
            session,
            user=user,
            identifier=pending.identifier,
            reason="bad_passphrase",
            ip=client_ip,
            user_agent=user_agent,
        )
        if isinstance(refused, _TooManyUnlocks):
            raise
        raise LockedError(NOT_THE_KEY) from refused

    _pending_logins.pop(pending_id or "", None)
    if pending.prepared is not None:
        # Opened this once by another answer; from now on the password does (D112).
        vault_keys.write(session, user, prepared=pending.prepared)
    if pending.tokens is not None:
        # They have waited with the sign-in, for up to thirty minutes, and one lasts ten.
        center.keep(user, pending.tokens, given_at=pending.created_at)
    token = _complete_login(
        session,
        user,
        identifier=pending.identifier,
        ip=client_ip,
        user_agent=user_agent,
        offline=pending.offline,
    )
    return LoginResult(
        token=token,
        pending_id=None,
        user=user,
        # The tick made on the form, honoured now that the vault is open — and, as on the
        # form's own path, never for a sign-in the gateway did not answer for.
        kept_token=_keep_if_asked(
            session,
            user,
            pending.remember and not pending.offline,
            was=kept_token,
            ip=client_ip,
            user_agent=user_agent,
        ),
    )


def who_can_open_the_vault(session: Session, pending_id: str | None) -> list[str]:
    """For a sign-in stopped at the vault step: the people whose own sign-in opens the vault,
    by name. Empty for anybody else, and when nobody's does.

    A person stopped there has been proven by the sign-in server and cannot open the vault
    with what they have — no copy of its key yet, or one made under a password they have
    since changed. The step asked them for the vault key and said nothing else, and on
    2026-11-17 the person in front of it had never been given one: what would have opened it
    was the first person signing in, and nothing said so (`bugs.md`, 2026-11-18).

    **Who is told.** Only the holder of a waiting sign-in at this stage: an id made a moment
    ago for somebody the sign-in server accepted, password and code. Nobody without one — and
    so no stranger at a server's public address — is told anything.

    **What is told.** A name, to ask: the full name, or the part of the address before the
    ``@`` where there is none. Never an address, which is somebody's sign-in name. Only people
    who are active here, are not this person, and hold a copy made under the password they
    have now (`vault_keys.opens_with_their_password`): asking anybody else to sign in would
    open nothing.
    """
    _expire_pending_logins()
    pending = _pending_logins.get(pending_id or "")
    if pending is None or pending.stage != "vault":
        return []
    people = session.scalars(
        select(User)
        .where(User.deleted_at.is_(None), User.active.is_(True), User.id != pending.user_id)
        .order_by(User.id)
    )
    return [
        _name_to_ask_for(person)
        for person in people
        if vault_keys.opens_with_their_password(session, person)
    ]


def _name_to_ask_for(user: User) -> str:
    """What to call a colleague on a screen in front of the sign-in: never their address."""
    name = (user.full_name or "").strip()
    return name or (user.email or "").split("@", 1)[0] or user.username


def _expire_pending_logins() -> None:
    cutoff = utcnow() - PENDING_LOGIN_TTL
    for pending_id in [k for k, v in _pending_logins.items() if v.created_at < cutoff]:
        _pending_logins.pop(pending_id, None)


# ------------------------------------------------------- one sign-in for both sites (D128)
#
# The operator, 2026-11-18: somebody already signed in at the website, with this app switched
# on for them, should not sign in a second time here. The website's session cookie is its own
# host's and never reaches this one, so the browser is *sent* there and comes back with a code
# (an authorization-code flow with PKCE; the website's half is its commit 7a3cc44):
#
#   start     state and verifier made; the browser goes to the sign-in server with the state
#             and the verifier's hash, and keeps the state in a cookie
#   callback  the state must be the cookie's and a waiting one, and is spent; the code is
#             exchanged once, server to server, with the verifier; then the local half below
#
# What stops what:
#   a forged sign-in     the state: a way back is believed only in the browser that was sent
#                        away, so a link somebody made signs nobody in as anybody
#   an intercepted code  the verifier: a code is worth nothing to whoever cannot show what
#                        hashes to its challenge, and that never left this process
#   a redirect elsewhere nothing a caller sends chooses an address: out goes to the gateway
#                        address this app was given, back goes to "/" on this host
#   a replay             the state is spent on first use; the code is the sign-in server's to
#                        spend, and it ends the session a code shown twice had opened
#
# Then the person, as the form finds them: by their address, or made — the first ever linked
# is the owner. With one difference the form does not have: no password comes with a hand-off,
# so a person made by one has none here until they sign in on the form once (`users.
# password_known`). And it opens nothing the form would need a password for (the vault).
#
# Server mode only. On a PC there is no second site.


class HandOffStopped(Exception):
    """A hand-off that ends at the gate, with the reason the gate is given — never a session.

    The reasons are a closed list (``HANDOFF_REASONS``): they go into an address
    (``/?signin=…``), and to the window that started a sign-in through the browser (D210), so
    nothing a caller or a gateway sent is ever one of them.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason if reason in HANDOFF_REASONS else "failed"


#: Where a hand-off can end other than in the app, as the gate is told it.
HANDOFF_REASONS = frozenset(
    {
        "expired",  # no state, not this browser's, used, run out — or a code that was refused
        "denied",  # the sign-in server: this account has no switch for this app
        "busy",  # the sign-in server: asked too often just now
        "suspended",  # the sign-in server: the account is suspended
        "unknown_app",  # the sign-in server does not know this app
        "unreachable",  # the sign-in server gave no answer
        "wait",  # this address has failed too often (D125)
        "new_installation",  # no vault yet: the first sign-in is on the form
        "switched_off",  # switched off on this installation
        "vault_shut",  # the vault is shut: a person opens it, on the form
        "password_first",  # a PC's browser (D210): no current copy yet, or somebody new here
        "revoked",  # the sign-in server revoked this PC's key: set up as a new computer (SI5)
        "failed",  # anything else
    }
)

#: The shapes the two halves of a way back come in. The state is this app's own
#: (`token_urlsafe(32)`: 43 characters) and the sign-in server takes 43 to 128; a code is the
#: sign-in server's (43 today), given room. Anything else is not a way back this app sent, and
#: ends at the gate like one — never in an error page, and a code is not sent on to be refused.
_STATE_SHAPE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
_CODE_SHAPE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


def handoff_offered() -> bool:
    """Whether this installation can send a browser to be vouched for: a server, with a
    gateway address it may use. What the gate reads to draw the button."""
    if not get_settings().server_mode:
        return False
    try:
        gateway.base_url()
    except gateway.CenterUnreachable:
        return False
    return True


def _expire_handoffs() -> None:
    cutoff = utcnow() - HANDOFF_TTL
    for state in [key for key, waiting in _handoffs.items() if waiting.created_at <= cutoff]:
        _handoffs.pop(state, None)


def begin_handoff() -> tuple[str, str]:
    """Send a browser off: the state it is to carry in its cookie, and the address to go to.

    Asks nobody who they are — that is the sign-in server's to say — and so anybody may call
    it. It gives them nothing: a random state, and an address made of this app's own gateway
    setting and project. The verifier stays here.
    """
    _expire_handoffs()
    state = pysecrets.token_urlsafe(32)
    verifier = pysecrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    try:
        url = gateway.authorize_url(state=state, challenge=challenge)
    except gateway.CenterUnreachable as exc:
        raise HandOffStopped("unreachable") from exc
    while len(_handoffs) >= MAX_WAITING_HANDOFFS:
        _handoffs.pop(next(iter(_handoffs)))  # the oldest: a dict keeps the order they came in
    _handoffs[state] = _Handoff(verifier=verifier)
    return state, url


def _take_handoff(state: str, cookie: str) -> str | None:
    """The verifier of a hand-off this browser started, **spent**: or ``None``.

    The state in the address must be the one in this browser's cookie before anything is
    looked up, so a state somebody else learned ends nobody's hand-off but their own.
    """
    _expire_handoffs()
    if not _STATE_SHAPE.match(state or "") or not _STATE_SHAPE.match(cookie or ""):
        return None
    if not hmac.compare_digest(state.encode("ascii"), cookie.encode("ascii")):
        return None
    waiting = _handoffs.pop(state, None)
    return waiting.verifier if waiting is not None else None


def _handoff_stopped(
    session: Session,
    reason: str,
    *,
    to: str,
    ip: str,
    user_agent: str,
    user: User | None = None,
    identifier: str = HANDOFF_IDENTIFIER,
    counts: bool = False,
    locked: bool = False,
    via: str = "handoff",
) -> HandOffStopped:
    """Write a hand-off that got nowhere into the same history a refused form goes into, and
    hand back what ends it. ``reason`` is this app's own word for the row; ``to`` is the gate's.
    ``via`` is which way back it was: ``handoff``, or ``browser`` — a PC's own (D210).

    ``counts`` is for what a guesser does — a way back with no state behind it, a code the
    sign-in server refused — and is counted against the **address** with the form's own
    count (D125), so the two ways in cannot be played one against the other. Never against a
    name: until the exchange is answered there is no name, only somebody at an address.
    """
    login_history.record(
        session,
        user=user,
        identifier=identifier,
        status=LoginStatus.LOCKED if locked else LoginStatus.FAILED,
        reason=reason,
        ip=ip,
        user_agent=user_agent,
    )
    audit.record(
        session,
        action="auth.login_locked" if locked else "auth.login_failed",
        actor=user.username if user is not None else "anonymous",
        entity_type="user",
        entity_id=user.id if user is not None else None,
        after={
            "identifier": identifier.strip().lower()[:254],
            "reason": reason,
            "ip": ip,
            "via": via,
        },
    )
    if counts:
        address = _address_key(ip)
        if address is not None:
            _note_failure(address, factor=ADDRESS_FAILURES_FACTOR)
    # As a refused form's is: written now, whatever becomes of the rest of the request.
    session.commit()
    return HandOffStopped(to)


#: The sign-in server's refusals of an exchange: this app's word for the row, where the gate
#: is sent, and whether it is what a guesser does. A code it will not take is one answer for
#: unknown, used, run out and wrong verifier, and it is the only one that counts.
_EXCHANGE_REFUSALS: dict[str, tuple[str, str, bool]] = {
    "INVALID_TOKEN": ("bad_code", "expired", True),
    "ACCOUNT_SUSPENDED": ("suspended", "suspended", False),
    "FORBIDDEN": ("not_switched_on", "denied", False),
    "NOT_FOUND": ("center_refused", "unknown_app", False),
    "RATE_LIMITED": ("center_throttled", "busy", False),
    gateway.INSTALLATION_REVOKED: ("installation_revoked", "revoked", False),
}

#: What the website sends a browser back with in place of a code.
_AUTHORIZE_ERRORS: dict[str, tuple[str, str]] = {
    "access_denied": ("not_switched_on", "denied"),
    "temporarily_unavailable": ("center_throttled", "busy"),
}


def finish_handoff(
    session: Session,
    *,
    state: str,
    cookie: str,
    code: str,
    error: str = "",
    client_ip: str = "",
    user_agent: str = "",
) -> str:
    """A browser came back. A session token, or :class:`HandOffStopped` with the gate's reason.

    In this order, each before the next. An address that has been stopped waits here too, and
    the sign-in server is not asked for it. The state must be this browser's and a waiting
    one; it is spent now, whatever follows. From there on it is :func:`_finish_with`, which a
    PC's own browser shares (D210).
    """
    flush_closures(session)
    address = _address_key(client_ip)
    if address is not None and _locked_until(address) is not None:
        raise _handoff_stopped(
            session, "rate_limited", to="wait", locked=True, ip=client_ip, user_agent=user_agent
        )

    verifier = _take_handoff((state or "").strip(), (cookie or "").strip())
    if verifier is None:
        raise _handoff_stopped(
            session, "bad_state", to="expired", counts=True, ip=client_ip, user_agent=user_agent
        )

    code = (code or "").strip()
    return _finish_with(
        session,
        exchange=lambda: gateway.exchange(
            code=code, verifier=verifier, device=center.device(session)
        ),
        code=code,
        error=error,
        client_ip=client_ip,
        user_agent=user_agent,
        via="handoff",
    )


def _finish_with(
    session: Session,
    *,
    exchange: Callable[[], gateway.SignedIn],
    code: str,
    error: str,
    client_ip: str,
    user_agent: str,
    via: str,
) -> str:
    """The rest of a way back, once its state is spent: the hand-off's (D128), and a PC's own
    browser's (D210). A session token, or :class:`HandOffStopped` with the gate's reason.

    What the website refused is said in words. A code that is not the shape of one is never
    sent on. Then **one** exchange — ``exchange``, which spends ``code`` with the verifier the
    caller took — and never a second: the sign-in server ends the session of a code shown
    twice. Only then this installation (:func:`_admit_by_handoff`). Every stop is written down
    as the form's refusals are, ``via`` the way back it was.
    """
    if error:
        reason, to = _AUTHORIZE_ERRORS.get(error, ("center_refused", "failed"))
        raise _handoff_stopped(session, reason, to=to, ip=client_ip, user_agent=user_agent, via=via)
    if not _CODE_SHAPE.match(code):
        raise _handoff_stopped(
            session,
            "bad_code",
            to="expired",
            counts=True,
            ip=client_ip,
            user_agent=user_agent,
            via=via,
        )

    try:
        answer = exchange()
    except gateway.CenterUnreachable as exc:
        log.warning("auth.center_unreachable", reason=str(exc)[:200])
        raise _handoff_stopped(
            session,
            "center_unreachable",
            to="unreachable",
            ip=client_ip,
            user_agent=user_agent,
            via=via,
        ) from exc
    except gateway.CenterRefusal as refusal:
        reason, to, counts = _EXCHANGE_REFUSALS.get(
            refusal.code, ("center_refused", "failed", False)
        )
        if gateway.installation_revoked(refusal):
            # Not *declined in the browser*: the person clicked Allow. The form is what signs a
            # new computer in, with the password that opens the vault (D210).
            reason, to, counts = "installation_revoked", "revoked", False
            _set_up_as_a_new_computer(session)
        raise _handoff_stopped(
            session, reason, to=to, counts=counts, ip=client_ip, user_agent=user_agent, via=via
        ) from refusal

    return _admit_by_handoff(session, answer, ip=client_ip, user_agent=user_agent, via=via)


def _admit_by_handoff(
    session: Session, answer: gateway.SignedIn, *, ip: str, user_agent: str, via: str = "handoff"
) -> str:
    """The local half: the sign-in server vouched for somebody — may they come in *here*?

    The form's own rules, in the form's order where it has one, with what a hand-off lacks —
    a password — said where it matters:

    * **no vault yet** — refused. The first sign-in of an installation is on the form: it
      makes the vault and shows its recovery key once, and a redirect has nowhere to show it;
    * **switched off here** — refused, whatever the sign-in server says (D115);
    * **somebody new, through a PC's own browser** (**D210**) — refused, whatever state the
      vault is in, and nobody made: a person's first sign-in on a PC is the password, on the
      form. An open vault there says only that somebody is signed in, not that this person
      ever typed a password here;
    * **the vault shut** — no session. The form opens it with the person's password through
      their copy of its key; a hand-off has no password to open anything with. Unless the
      server was told to open it for whoever the sign-in server vouches for (**D129**,
      ``TGSELL_SERVER_OPENS_VAULT``): then it does, with its own copy, and says for whom. Or,
      on a PC, the person came back through its own browser (**D210**) and is somebody this
      PC already knows, whose own password opens the vault here: then the copy sealed to this
      installation opens it in that password's place. For nobody else — not one whose copy
      was never made, or is behind their password. The owner chose *the password once, then
      the browser*: the browser stands in for typing a password that opens the vault, and is
      never a way to a vault that person's password would not have opened;
    * **the person** — found by their address, or, by a hand-off, made: the first person ever
      linked here is the owner, later ones members (as :func:`_link_member`). One made here
      has **no password known** (`users.NO_PASSWORD_KNOWN`), and so no copy of the vault's key
      either: what asks for a password — the PIN everybody chooses, a new recovery key — says
      so, and works after one sign-in on the form;
    * then the session, as the form's: tokens kept, `_complete_login`, written down ``via``
      the way back it came — ``handoff``, or ``browser``.

    Nobody is made until everything that could still refuse has been asked. And a person who
    has a PIN arrives with the curtain drawn (:func:`_complete_login`), so a session left open
    at the website is not, by itself, the app.

    A hand-off that stops here was already vouched for, so the session the exchange opened at
    the sign-in server is ended rather than left behind with nobody holding its tokens.
    """
    identifier = (answer.member.email or "").strip().lower()
    user = users.find_by_identifier(session, identifier)

    def stopped(reason: str, to: str) -> HandOffStopped:
        _end_at_the_gateway(answer.tokens)
        return _handoff_stopped(
            session,
            reason,
            to=to,
            user=user,
            identifier=identifier,
            ip=ip,
            user_agent=user_agent,
            via=via,
        )

    if not is_initialised(session):
        raise stopped("no_vault", "new_installation")
    if user is not None and not user.active:
        raise stopped("inactive", "switched_off")
    # Through a PC's own browser, only somebody this PC already knows (D210): a person's first
    # sign-in here is the password, on the form, whatever state the vault is in.
    if user is None and via == "browser":
        raise stopped("password_first", "password_first")
    # Shut, it stays shut — unless this server was told to open it for whoever the sign-in
    # server vouches for, and has a copy of the key that opens under its pepper (D129); or this
    # PC's own copy opens it (D210), for a person it knows whose own password opens it here.
    whom = user.username if user is not None else identifier
    if (
        not secret_box.unlocked
        and not server_vault.open_for(session, whom=whom)
        and not (
            user is not None
            and vault_keys.opens_with_their_password(session, user)
            and installation_vault.open_for(session, whom=whom)
        )
    ):
        raise stopped("vault_shut", "vault_shut")

    if user is None:
        user = users.create_center_member(
            session,
            email=identifier,
            password=None,
            full_name=answer.member.display_name,
            role=UserRole.OWNER if _nobody_linked_yet(session) else UserRole.MEMBER,
            via=via,
        )
    elif user.center_linked_at is None:
        user.center_linked_at = utcnow()
        audit.record(
            session,
            action="user.linked",
            actor=user.username,
            entity_type="user",
            entity_id=user.id,
            note="came in from the website for the first time on this installation",
        )
    if answer.member.display_name and not user.full_name:
        user.full_name = users.normalise_full_name(answer.member.display_name)
    _note_account(user, answer.member)
    center.keep(user, answer.tokens)
    return _complete_login(
        session, user, identifier=identifier, ip=ip, user_agent=user_agent, via=via
    )


def _end_at_the_gateway(tokens: gateway.Tokens) -> None:
    """End a session at the sign-in server that nobody here is going to hold. Best effort: it
    runs out by itself, and a hand-off that is ending does not wait on a network."""
    with contextlib.suppress(gateway.CenterUnreachable, gateway.CenterRefusal):
        gateway.sign_out(tokens.access_token)


# ------------------------------------------------------- a PC's own browser (D210)
#
# The owner, 2026-11-23: a button on the gate that sends the person to sabamobela.com in their
# own browser, and signs the app in once the website says it is them — nothing typed here. The
# website's half (its HB-12; RFC 8252) sends that browser back to this PC's own address with a
# one-time code issued against this installation's key, and the code is spent once, with a
# proof of that key (`infra/installation_key`, RFC 9449): one read off the loopback is worth
# nothing to anybody without the key.
#
#   start     the window asks: state and verifier made, and the address handed back for the
#             window to open. Refused while there is no vault — the first sign-in is the form,
#             which makes it — and while the vault is shut with no current copy of its key
#             sealed to this installation: the password first
#   callback  the system browser comes back: the state is spent, then the hand-off's own steps
#             (`_finish_with`, `_admit_by_handoff`). The outcome is written down here and never
#             set as a cookie: the browser that came back is not the app's window
#   status    the window asks how it went
#   claim     the window takes the session into its own jar — once
#
# A PC's only: on a server the routes do not exist, and the hand-off is as it was. One process
# on a PC, so what waits is kept in memory, as the hand-off's is.


@dataclass(frozen=True)
class DeviceSignInStarted:
    """Where the window sends this PC's browser, and the state it asks about afterwards."""

    state: str
    authorize_url: str


@dataclass(frozen=True)
class DeviceSignInClaim:
    """What the window takes, once: the session, and the kept sign-in when *Keep me signed in*
    was ticked at the start (**D208**)."""

    token: str
    kept_token: str | None


def _expire_device_sign_ins() -> list[_DeviceSignIn]:
    """Forget what has waited too long, by the clock as it is now, and hand back what went. With
    the lock held: a session among them is ended once it is let go (:func:`_end_unclaimed`)."""
    cutoff = utcnow() - DEVICE_SIGN_IN_TTL
    stale = [key for key, waiting in _device_sign_ins.items() if waiting.created_at <= cutoff]
    return [_device_sign_ins.pop(state) for state in stale]


def _end_unclaimed(gone: list[_DeviceSignIn]) -> None:
    """Sign-ins through the browser that left the store with nobody having claimed them.

    The session one ended in ends too (``not_claimed``): nobody holds it, and it must never be
    what keeps the vault open after the last person has signed out. A sign-in kept for it is
    ended as soon as a database session is to hand (:func:`flush_closures`). Never with the
    store's lock held, because ending a session sweeps the store.
    """
    for waiting in gone:
        if waiting.token is not None:
            entry = _tokens.get(waiting.token)
            _drop_token(waiting.token, reason="not_claimed")
            if entry is not None and entry.user_id is not None:
                # Ended like a sign-out once a database session is to hand (D218): with nobody
                # of theirs left here, this PC's session at the sign-in server ends and the
                # sealed refresh token is forgotten -- a bare drop left both behind.
                _unclaimed_people.append(entry.user_id)
        if waiting.kept_token is not None:
            _unclaimed_kept.append(waiting.kept_token)


def _sweep_device_sign_ins() -> None:
    """The store's sweep, with whatever it lets go ended."""
    with _device_sign_ins_lock:
        gone = _expire_device_sign_ins()
    _end_unclaimed(gone)


def begin_device_sign_in(
    session: Session, *, redirect_uri: str, keep: bool, window_secret: str
) -> DeviceSignInStarted:
    """The window's click: where to send this PC's browser, and the state to ask about after.

    Refused before anything is made — :class:`HandOffStopped`, with the gate's reason — where
    a sign-in through the browser could only end at the gate: no vault yet
    (``new_installation``); the vault shut, with no current copy of its key sealed to this
    installation to open it with (``password_first``); no gateway address this app may use
    (``unreachable``). ``redirect_uri`` is this app's own callback on ``127.0.0.1``, which the
    route makes; ``keep`` is *Keep me signed in*, honoured when the sign-in completes (D208).

    ``window_secret`` is the window's own, made by the route and set on the window's response
    only: the state travels through the system browser, so it is the secret — never the state
    — that lets a window read the outcome or claim the session (:func:`claim_device_sign_in`).

    The verifier stays here. The address carries its hash, the state, this installation's key
    by its thumbprint, and the way back.
    """
    if not is_initialised(session):
        raise HandOffStopped("new_installation")
    if not secret_box.unlocked and not installation_vault.ready(session):
        raise HandOffStopped("password_first")
    state = pysecrets.token_urlsafe(32)
    verifier = pysecrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    try:
        url = gateway.device_authorize_url(
            state=state,
            challenge=challenge,
            redirect_uri=redirect_uri,
            device=center.device(session),
        )
    except gateway.CenterUnreachable as exc:
        raise HandOffStopped("unreachable") from exc
    with _device_sign_ins_lock:
        gone = _expire_device_sign_ins()
        # Capped as the hand-offs are, the oldest giving way: only this PC's window starts
        # one, so the cap is for a window gone wrong.
        while len(_device_sign_ins) >= MAX_WAITING_HANDOFFS:
            gone.append(_device_sign_ins.pop(next(iter(_device_sign_ins))))
        _device_sign_ins[state] = _DeviceSignIn(
            verifier=verifier,
            redirect_uri=redirect_uri,
            keep=keep,
            window_secret=window_secret,
            created_at=utcnow(),
        )
    _end_unclaimed(gone)
    return DeviceSignInStarted(state=state, authorize_url=url)


def _spend_device_sign_in(state: str) -> tuple[_DeviceSignIn, str] | None:
    """The sign-in this state names and its verifier, the state **spent** — or ``None`` for one
    this PC is not waiting on: never started here, come back already, or waited too long."""
    if not _STATE_SHAPE.match(state):
        return None
    taken = None
    with _device_sign_ins_lock:
        gone = _expire_device_sign_ins()
        waiting = _device_sign_ins.get(state)
        if waiting is not None and waiting.verifier is not None:
            taken = waiting, waiting.verifier
            waiting.verifier = None
    _end_unclaimed(gone)
    return taken


def _write_down(
    state: str,
    waiting: _DeviceSignIn,
    status: Literal["completed", "failed"],
    *,
    reason: str | None = None,
    token: str | None = None,
    kept_token: str | None = None,
) -> None:
    """The outcome, for the window: all of it at once, under the lock its questions take.

    A sign-in that has left the store meanwhile — it waited too long, gave way, or the vault
    was locked — has no window left to read it, and a session it ended in is ended instead.
    """
    with _device_sign_ins_lock:
        waiting.status = status
        waiting.reason = reason
        waiting.token = token
        waiting.kept_token = kept_token
        gone = _device_sign_ins.get(state) is not waiting
    if gone:
        _end_unclaimed([waiting])


def finish_device_sign_in(
    session: Session,
    *,
    state: str,
    code: str,
    error: str,
    client_ip: str,
    user_agent: str,
) -> bool:
    """The system browser came back to this PC's callback. The outcome is written down for the
    window, and nothing is raised: the caller's answer is a page in a browser that is not the
    app's window. It is told only whether the sign-in ended in a session (``True``), to word
    that page — never the reason, which is the window's to read.

    The state is spent first, whatever follows, so a way back is believed once. One this PC is
    not waiting on — never started here, come back already, past its fifteen minutes — writes
    nothing and asks nobody. Then the hand-off's own order (:func:`_finish_with`): the
    website's refusal in words, one exchange, this installation's rules
    (:func:`_admit_by_handoff`), each stop written down ``via: browser``.

    A sign-in that ends in a session leaves it here, with a kept sign-in when *Keep me signed
    in* was ticked, and everything it wrote is committed before the window can see it (as
    :func:`_complete_login` commits before there is a token). One that ends at the gate leaves
    the gate's reason. Anything else leaves ``failed``, and nothing of it half done: no session
    nobody will claim, no vault open for nobody.
    """
    state = (state or "").strip()
    taken = _spend_device_sign_in(state)
    if taken is None:
        # Forged, replayed, or a window's old one. Its value is not logged: while it waits, a
        # state is what claims the session.
        log.warning("auth.device_sign_in_unknown_state")
        return False
    waiting, verifier = taken
    code = (code or "").strip()
    token: str | None = None
    try:
        flush_closures(session)
        # As the hand-off has it — though a PC counts no addresses (`_address_key`).
        address = _address_key(client_ip)
        if address is not None and _locked_until(address) is not None:
            raise _handoff_stopped(
                session,
                "rate_limited",
                to="wait",
                locked=True,
                ip=client_ip,
                user_agent=user_agent,
                via="browser",
            )
        token = _finish_with(
            session,
            exchange=lambda: gateway.device_token(
                code=code,
                verifier=verifier,
                redirect_uri=waiting.redirect_uri,
                device=center.device(session),
            ),
            code=code,
            error=error,
            client_ip=client_ip,
            user_agent=user_agent,
            via="browser",
        )
        kept_token = None
        if waiting.keep:
            user = session.get(User, _tokens[token].user_id)
            assert user is not None
            kept_token = kept_sign_ins.keep(session, user, ip=client_ip, user_agent=user_agent)
        session.commit()
    except HandOffStopped as stopped:
        # Already written down and committed, as a refused form's is (`_handoff_stopped`).
        _write_down(state, waiting, "failed", reason=stopped.reason)
        return False
    except Exception as exc:
        session.rollback()
        if token is not None:
            _drop_token(token, reason="failed")
        elif not _tokens:
            secret_box.lock()
        # By its kind only: its words may carry what it was writing.
        log.error("auth.device_sign_in_failed", reason=type(exc).__name__)
        _write_down(state, waiting, "failed", reason="failed")
        return False
    _write_down(state, waiting, "completed", token=token, kept_token=kept_token)
    return True


def _is_the_window(waiting: _DeviceSignIn | None, window_secret: str) -> bool:
    """Is this the window that started the sign-in? Compared in constant time, and a caller
    with no secret to show is no window at all."""
    return (
        waiting is not None
        and bool(window_secret)
        and hmac.compare_digest(waiting.window_secret.encode(), window_secret.encode())
    )


def device_sign_in_status(
    state: str, *, window_secret: str
) -> tuple[Literal["waiting", "completed", "failed", "unknown"], str | None]:
    """How a sign-in through the browser stands, for the window that started it: ``waiting``;
    ``completed``, with a session to claim; ``failed``, with the gate's reason; or ``unknown``
    — a state this PC is not waiting on: never started here, claimed, or past its time. The
    same word for a caller that is not the window that started it: the state travelled
    through the system browser, and is not a secret."""
    with _device_sign_ins_lock:
        gone = _expire_device_sign_ins()
        waiting = _device_sign_ins.get(state or "")
        standing: tuple[Literal["waiting", "completed", "failed", "unknown"], str | None] = (
            "unknown",
            None,
        )
        if waiting is not None and _is_the_window(waiting, window_secret):
            standing = (waiting.status, waiting.reason)
    _end_unclaimed(gone)
    return standing


def claim_device_sign_in(state: str, *, window_secret: str) -> DeviceSignInClaim | None:
    """The session a sign-in through the browser ended in — **once**, and then the state names
    nothing. ``None`` for anything else: still waiting, failed, claimed already, past its time,
    or never started here — and for a caller that is not the window that started it, which
    consumes nothing."""
    claimed = None
    with _device_sign_ins_lock:
        gone = _expire_device_sign_ins()
        waiting = _device_sign_ins.get(state or "")
        if (
            waiting is not None
            and _is_the_window(waiting, window_secret)
            and waiting.status == "completed"
            and waiting.token is not None
        ):
            claimed = DeviceSignInClaim(token=waiting.token, kept_token=waiting.kept_token)
            del _device_sign_ins[state]
    _end_unclaimed(gone)
    return claimed


def _unclaimed_tokens() -> set[str]:
    """The sessions sign-ins through the browser ended in that nobody has claimed yet."""
    with _device_sign_ins_lock:
        return {w.token for w in _device_sign_ins.values() if w.token is not None}


def _end_unclaimed_of(user_id: int) -> None:
    """End the unclaimed sign-ins through the browser that are this person's."""
    with _device_sign_ins_lock:
        theirs = [
            state
            for state, waiting in _device_sign_ins.items()
            if waiting.token is not None
            and (entry := _tokens.get(waiting.token)) is not None
            and entry.user_id == user_id
        ]
        gone = [_device_sign_ins.pop(state) for state in theirs]
    for waiting in gone:
        if waiting.token is not None:
            _drop_token(waiting.token, reason="not_claimed")
        if waiting.kept_token is not None:
            _unclaimed_kept.append(waiting.kept_token)


def cancel_device_sign_in(session: Session, state: str, *, window_secret: str) -> bool:
    """The window gave up on a sign-in through the browser it started (*Cancel*, *Use a
    password instead*, or the window going): it ends here, whatever the browser does next
    (D218). Before, only the window stopped asking, and a late *Allow* still opened the vault
    and made a session nobody could claim. One that already ended in a session is signed out
    as a sign-out would be. Only the window that started it may: anything else changes nothing.
    """
    with _device_sign_ins_lock:
        waiting = _device_sign_ins.get(state or "")
        if waiting is None or not _is_the_window(waiting, window_secret):
            return False
        del _device_sign_ins[state]
    if waiting.kept_token is not None:
        _unclaimed_kept.append(waiting.kept_token)
    if waiting.token is not None:
        logout(session, waiting.token, reason="not_claimed")
    else:
        flush_closures(session)
    return True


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
        # A sign-in through the browser that nobody claimed is no other session of theirs: it
        # must not keep this PC's session at the sign-in server, or the vault, alive (D218).
        unclaimed = _unclaimed_tokens()
        last = not any(
            other.user_id == entry.user_id
            for key, other in _tokens.items()
            if key != token and key not in unclaimed
        )
        if last:
            _end_unclaimed_of(entry.user_id)
            # Before the token goes: with the last session the vault locks, and the sealed
            # refresh token can no longer be read.
            _end_at_center(session, entry.user_id)
            # This PC's session at the sign-in server has just been ended, so nothing can
            # answer for a sign-in kept for this person any more (D208): they go with it,
            # whichever window made them. The route ends this window's own in every case.
            kept_sign_ins.forget_person(session, entry.user_id, reason=reason)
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
    # And every sign-in through the browser on its way (D210): one that has come back holds a
    # session, ended with the rest, and one still out comes back to nothing.
    with _device_sign_ins_lock:
        gone = list(_device_sign_ins.values())
        _device_sign_ins.clear()
    _end_unclaimed(gone)
    # And every sign-in kept on this PC (D208): each holds a copy of the key that was just
    # dropped. Locking the vault means the next person in gives their password and code.
    kept = kept_sign_ins.forget_everybody(session)
    # This installation's copy too (D210), for the same reason: a sign-in through the browser
    # opens nothing now, until a password has opened the vault on the form again.
    installation_vault.forget(session, reason="vault_locked")
    audit.record(
        session,
        action="vault.locked",
        actor=actor,
        entity_type="vault",
        entity_id="local",
        after={"sessions_ended": ended, "kept_sign_ins_ended": kept},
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


# ------------------------------------------------------- the screen lock (D80)
#
# Two locks, and they are not the same lock. ``lock_vault`` drops the data key and ends
# *everyone's* session — the security boundary, and a heavy thing to do to other people. The
# screen lock covers **this** session's screen while its owner is away from the desk: the
# process keeps its key, the worker keeps running, the other browsers never notice, and a
# short PIN draws the curtain back. A desktop lock over an already-decrypted disk, and the
# reason the PIN is allowed to be short is exactly that it opens nothing at rest.


class ScreenLockError(AppError):
    code = "auth.screen_locked"
    http_status = 403
    title = "The screen is locked"


class NoPinError(AppError):
    code = "auth.no_screen_pin"
    http_status = 409
    title = "No PIN yet"


#: How long a PIN is. One length rather than a range, chosen by the operator: a field that
#: is either full or not is quicker to read than one that might be finished, and it lets the
#: screen say the rule in three words instead of a sentence.
PIN_LENGTH = 5


def check_pin(pin: str) -> str:
    """The PIN rules, in one place. Returns it stripped, or raises.

    Five digits, which is what a person will actually type one-handed on the way out of the
    room. Two shapes are refused and no more: one digit repeated and a straight run. They are
    the first things anybody tries, and rejecting them costs the honest user nothing; going
    further — dictionaries, birthdays — would be guarding a screen with the manners of a bank.
    """
    pin = (pin or "").strip()
    if not pin.isdigit():
        raise ValidationError("A PIN is digits only.")
    if len(pin) != PIN_LENGTH:
        raise ValidationError(f"A PIN is exactly {PIN_LENGTH} digits.")
    if len(set(pin)) == 1:
        raise ValidationError("That is one digit repeated. Choose something else.")
    runs = "0123456789"
    if pin in runs or pin in runs[::-1]:
        raise ValidationError("That is a straight run of digits. Choose something else.")
    return pin


def set_screen_pin(session: Session, user: User, pin: str) -> None:
    """Choose or change the PIN. The caller has already proved the account password."""
    user.screen_pin_hash = passwords.hash_password(check_pin(pin))
    user.screen_pin_set_at = utcnow()
    audit.record(
        session,
        action="auth.screen_pin_set",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
    )


def clear_screen_pin(session: Session, user: User) -> None:
    """Give the PIN up. Any session of this person that is locked is let back in: the way
    out of a locked screen must not be a door that was just bricked up."""
    user.screen_pin_hash = None
    user.screen_pin_set_at = None
    for entry in _tokens.values():
        if entry.user_id == user.id:
            entry.locked_at = None
            entry.pin_attempts = 0
    audit.record(
        session,
        action="auth.screen_pin_cleared",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
    )


def has_screen_pin(session: Session, user_id: int | None) -> bool:
    if user_id is None:
        return False
    user = session.get(User, user_id)
    return bool(user is not None and user.screen_pin_hash)


def screen_locked(token: str | None) -> bool:
    entry = _tokens.get(token or "")
    return entry is not None and entry.locked_at is not None


def lock_screen(session: Session, token: str | None) -> None:
    """Draw the curtain on this session. Instant, and asks nothing: the whole value of a
    screen lock is that it happens in the time it takes to stand up."""
    entry = _tokens.get(token or "")
    if entry is None or entry.user_id is None:
        raise AuthError("Sign in first.")
    if not has_screen_pin(session, entry.user_id):
        raise NoPinError("Choose a PIN first — it is the only way back to this screen.")
    if entry.locked_at is not None:
        return  # already drawn; locking twice is not an error
    entry.locked_at = utcnow()
    entry.pin_attempts = 0
    audit.record(
        session,
        action="auth.screen_locked",
        actor=entry.username,
        entity_type="user",
        entity_id=entry.user_id,
    )


def unlock_screen(
    session: Session,
    token: str | None,
    pin: str = "",
    password: str = "",
    *,
    kept_token: str | None = None,
) -> None:
    """The PIN — or the account password, which is the way back when the PIN is forgotten.

    The password is **not** a weaker door. Anyone holding it can open a session of their own
    at ``/auth/login``; refusing it here would only strand the person who owns the desk, and
    from §217 a sign-in ends on this screen, so "sign out and try again" is a loop rather than
    an escape. Wrong tries of either kind share one ceiling.

    Nothing here touches the vault: the process held its key throughout, which is the whole
    difference between this and ``lock_vault``.

    **A wrong try is committed before it is refused.** The refusal is an error, and an error
    takes the request's transaction back: the row that says somebody tried, and at the fifth
    everything the fifth takes, were written and undone in one breath, and only the session
    in memory went (the security audit of 2026-12-26). ``kept_token`` is this window's kept
    sign-in (D208), which goes at the fifth as it does in :func:`prove_password_again`.
    """
    entry = _tokens.get(token or "")
    if entry is None or entry.user_id is None:
        raise AuthError("That session has ended. Sign in again.")
    if entry.locked_at is None:
        return  # nothing to undo
    user = session.get(User, entry.user_id)
    if user is None or not user.screen_pin_hash:
        # The PIN was given up from another window while this one sat locked. Let it in
        # rather than strand a session with no key to its own door.
        entry.locked_at = None
        entry.pin_attempts = 0
        return

    given_pin = (pin or "").strip()
    given_password = password or ""
    matched = bool(given_pin) and passwords.verify_password(user.screen_pin_hash, given_pin)
    if not matched and given_password:
        matched = passwords.verify_password(user.password_hash, given_password)
    if matched:
        entry.locked_at = None
        entry.pin_attempts = 0
        audit.record(
            session,
            action="auth.screen_unlocked",
            actor=user.username,
            entity_type="user",
            entity_id=user.id,
            after={"with": "password" if not given_pin else "pin"},
        )
        return

    entry.pin_attempts += 1
    left = MAX_FAILED_PIN - entry.pin_attempts
    audit.record(
        session,
        action="auth.screen_pin_failed",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
        after={"attempt": entry.pin_attempts},
    )
    if left <= 0:
        # This PC's copy of the vault's key goes too (D218): without it a sign-in through the
        # browser is refused until a password opens the vault on the form, so five wrong tries
        # cannot be bought back again and again with one click on *Allow* -- as five wrong
        # tries end a kept sign-in for good (D208). And this window's own kept sign-in, which
        # asks for the same PIN and counts five tries of its own.
        installation_vault.forget(session, reason="screen_pin_exhausted")
        kept_sign_ins.forget(session, kept_token, reason="screen_pin_exhausted")
        logout(session, token, reason="screen_pin_exhausted")
        session.commit()
        raise AuthError("Too many wrong tries. Sign in again with your password.")
    session.commit()
    what = "That password did not match." if given_password else "That PIN did not match."
    raise AuthError(
        f"{what} {left} {'try' if left == 1 else 'tries'} left before this session ends."
    )


# ------------------------------------------------- a kept sign-in comes back (D208)
#
# The owner, 2026-11-22: closing the app and opening it again asked for the email, the password
# and the authenticator code every time. A person who ticked *Keep me signed in* comes back
# with their PIN instead (``services/kept_sign_ins`` says what is kept, and what it costs).
#
# What stops what:
#   a stranger at the keyboard   the PIN — or the password — is asked before anything opens,
#                                and five wrong tries end the kept sign-in for good
#   a copied data folder         it holds no token: the row is found by a hash, and the copy
#                                of the vault's key in it is sealed under the token itself
#   a cookie taken elsewhere     the copy is sealed under this PC's pepper as well
#   a member switched off        the sign-in server is asked before anybody is let in, exactly
#                                as it is asked every five minutes of everybody signed in
#   a lost password or PC        signing out, *sign out everywhere else*, locking the vault, a
#                                changed password at the website: each ends it
#
# Nothing is signed in while the app is closed, and the vault is shut: what is kept is the
# means to come back, not a session.


def kept_offer(session: Session, kept_token: str | None) -> dict | None:
    """What a signed-out window holding a kept sign-in is told: whose it is, and what they
    come back with. ``None`` for a window that holds none that still lasts.

    Told to the holder of the token and to nobody else, and only ever on a PC: the name and
    the address of the account this very window was asked to keep.
    """
    row = kept_sign_ins.find(session, kept_token)
    if row is None:
        return None
    user = session.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.active:
        return None
    return {
        "name": _name_to_ask_for(user),
        "email": user.email,
        "pin_set": bool(user.screen_pin_hash),
        "until": row.expires_at,
    }


def resume(
    session: Session,
    kept_token: str | None,
    *,
    pin: str = "",
    password: str = "",
    client_ip: str = "",
    user_agent: str = "",
) -> str:
    """A kept sign-in comes back. A session token, or the reason there is none.

    In this order, each before the next:

    * **the row** — this window's token must name a kept sign-in that still lasts, for a
      person who is still here. Otherwise the form is the way in (:class:`KeptSignInEnded`);
    * **the PIN, or the password** — before anything is opened. A wrong one is written down
      and counted on the row, so a restart hands out no more tries, and the fifth ends the
      kept sign-in. The password is not a weaker door here either: it is the one this PC last
      saw the sign-in server accept, and the way back for a PIN nobody remembers (as on a
      locked screen);
    * **the vault** — opened with the copy this sign-in left, if it is shut. A copy that does
      not open (the folder was moved to another PC), or opens to a key the vault no longer
      uses, ends the kept sign-in instead;
    * **the sign-in server** — asked now, as it is every five minutes of everybody signed in
      (``center_keepalive``). *No* signs the person out everywhere here and ends what was
      kept; no answer is the seven offline days, and past them the same;
    * **the session** — as a sign-in's, written down as ``via: kept_sign_in``, and *not* behind
      the curtain a sign-in ends on (§217): the PIN was given a moment ago.

    If it stops after the vault was opened here, the vault is shut again: nobody is signed
    in, and an open vault with nobody signed in is what the last session's end forbids.
    """
    flush_closures(session)
    ended = "Sign in with your email, password and authenticator code."
    row = kept_sign_ins.find(session, kept_token)
    if row is None:
        raise KeptSignInEnded(f"That sign-in is no longer kept on this PC. {ended}")
    user = session.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.active:
        kept_sign_ins.forget(session, kept_token, reason="revoked")
        session.commit()  # the request ends in an error, and its transaction with it
        raise KeptSignInEnded("This account is no longer available on this PC.")

    given_pin = (pin or "").strip()
    given_password = password or ""
    matched = bool(
        given_pin
        and user.screen_pin_hash
        and passwords.verify_password(user.screen_pin_hash, given_pin)
    )
    if not matched and given_password and users.password_known(user):
        matched = passwords.verify_password(user.password_hash, given_password)
    if not matched:
        by_password = bool(given_password) and not given_pin
        row.failed_attempts = (row.failed_attempts or 0) + 1
        left = MAX_FAILED_PIN - row.failed_attempts
        if left <= 0:
            kept_sign_ins.forget(session, kept_token, reason="too_many_tries")
        # Not counted against the name: the tries are the row's own, and locking the account
        # for a wrong PIN would punish its owner for whoever sat down at the desk.
        _record_failure(
            session,
            user=user,
            identifier=user.email,
            reason="bad_password" if by_password else "bad_pin",
            ip=client_ip,
            user_agent=user_agent,
            count=False,
        )
        if left <= 0:
            raise KeptSignInEnded(f"Too many wrong tries. {ended}")
        what = "That password did not match." if by_password else "That PIN did not match."
        raise AuthError(
            f"{what} {left} {'try' if left == 1 else 'tries'} left before you sign in with "
            "your email, password and code again."
        )

    dek = kept_sign_ins.key_of(row, kept_token or "")
    if dek is None or (secret_box.unlocked and not kept_sign_ins.is_the_key_in_use(dek)):
        kept_sign_ins.forget(session, kept_token, reason="does_not_open")
        session.commit()
        raise KeptSignInEnded(f"This PC can no longer open that kept sign-in. {ended}")

    opened_here = not secret_box.unlocked
    if opened_here:
        secret_box.unlock(dek)
    try:
        # Imported here: `center_keepalive` signs people out through this module.
        from . import center_keepalive

        verdict, why = center_keepalive.ask_now(session, user)
        if verdict == "signed_out":
            # Asking has ended their sessions here and everything kept for them, and written
            # down why. That is this request's outcome, so it is kept through the refusal.
            session.commit()
            if why == "offline_too_long":
                raise CenterUnavailableError(
                    "The sign-in server cannot be reached, and this PC last reached it for you "
                    f"more than {gateway.OFFLINE_DAYS} days ago. Connect to the internet and "
                    "sign in again."
                )
            raise KeptSignInEnded(f"The sign-in server no longer allows this sign-in. {ended}")
        if opened_here:
            audit.record(
                session,
                action="vault.unlocked",
                actor=user.username,
                entity_type="vault",
                entity_id="local",
                after={"with": "kept_sign_in"},
            )
            from ..jobs import rearm_vault_jobs

            rearm_vault_jobs(session)
        row.failed_attempts = 0
        row.last_used_at = utcnow()
        token = _complete_login(
            session,
            user,
            identifier=user.email,
            ip=client_ip,
            user_agent=user_agent,
            offline=verdict == "offline",
            via="kept_sign_in",
        )
    except BaseException:
        if opened_here and not _tokens:
            secret_box.lock()
        raise
    # The PIN — or the password — was given a moment ago: this session does not open behind
    # the curtain a sign-in ends on (§217).
    _tokens[token].locked_at = None
    return token


# --- enrolment (all require an authenticated, unlocked principal) ------------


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
    kept_token: str | None = None,
) -> dict:
    """Two different facts, deliberately separate — and now a third: *who*.

    ``unlocked`` — this *process* holds the data key, so it can decrypt.
    ``authenticated`` — this *browser* holds a live session, so it may act.
    ``user`` — the person that session belongs to, or ``None`` for a passphrase-only one.

    Autounlock (development) makes the first true without the second, and the UI must
    follow the second: otherwise it renders a working app in which every call 401s.

    ``kept_sign_in`` is a fourth, for a window that holds no session but was asked to keep a
    sign-in (**D208**): whose it is, so the gate draws *welcome back* and the PIN rather than
    the form. Read from the row every time and never from memory, so it is gone the moment
    the kept sign-in is.
    """
    flush_closures(session)
    label, _local = _classify_ip(client_ip)
    # Asking is not acting: the shell's thirty-second poll must not keep a session alive.
    principal = principal_for(token, session, slide=False)
    authenticated = principal is not None
    have_users = users_exist(session)
    stage = pending_stage(pending_id)
    vault_required = have_users and stage == "vault" and not authenticated

    if have_users:
        twofa_required = stage == "twofa" and not authenticated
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
        "twofa_pending_id": pending_id if twofa_required and have_users else None,
        "vault_required": vault_required,
        "vault_pending_id": pending_id if vault_required else None,
        "vault_openers": who_can_open_the_vault(session, pending_id) if vault_required else [],
        "vault_pending_until": pending_until(pending_id) if vault_required else None,
        "handoff_offered": handoff_offered(),
        # The form's *Forgot password?*: the website's own page, made of this app's settings.
        # In local mode that page is on the closed server (D261), so it is not offered.
        "password_reset_url": None if local_mode.active() else gateway.password_reset_url(),
        # The sign-in is checked on this PC, not by the sign-in server (D261): the form says so.
        "local_mode": local_mode.active(),
        # The copy on a server (D125): the screens leave the Windows-only parts out (V2b).
        "on_a_server": get_settings().server_mode,
        # The installed app (D237): the screens leave start.bat's parts out, its window first.
        "installed_app": get_settings().installed_app,
        # Where the desktop app's read-only details are changed (2026-11-25): the site's own
        # My account. The site itself changes them in place, so it has none.
        "account_url": None if get_settings().server_mode else gateway.account_url(),
        # Where Help's *API reference* opens on a PC: center's (D219). The site has its own.
        "api_reference_url": None if get_settings().server_mode else gateway.api_reference_url(),
        # The website's own address (D254): the key dialog links to a client's Admin Portal page.
        "website_url": gateway.website_url(),
        "password_known": _password_known(session, principal),
        "screen_locked": bool(principal and principal.screen_locked),
        "screen_pin_set": bool(principal and has_screen_pin(session, principal.user_id)),
        "recovery_key_unsaved": _unsaved_key_for(session, principal),
        "users_exist": have_users,
        "login_required": (
            have_users and not authenticated and not twofa_required and not vault_required
        ),
        # Only for a window with nobody signed in and no sign-in half made on the form: a
        # person in the middle of the vault step is not offered a different way in.
        "kept_sign_in": (
            kept_offer(session, kept_token) if not authenticated and not vault_required else None
        ),
        "claim_required": not have_users,
        "user": _principal_summary(session, principal) if principal else None,
        **_offline_facts(session, token if authenticated else None, principal),
        "client_ip": client_ip,
        "client_label": label,
        "device": _describe_device(user_agent),
    }


def _unsaved_key_for(session: Session, principal: Principal | None) -> datetime | None:
    """For an owner, when the recovery key nobody has said is saved was made (**D244**), so the
    gate can ask. Nobody else is told: only an owner can make a new one (D127), or say this one
    is saved, so for anybody else it would be a worry with no way out."""
    if principal is None or principal.kind != "user" or not principal.allows("safety.override"):
        return None
    return recovery_key_unsaved(session)


def _password_known(session: Session, principal: Principal | None) -> bool:
    """``False`` only for a signed-in person this installation has never seen a password for
    (**D128**): what the PIN step reads to say *sign in here once* instead of asking for one."""
    if principal is None or principal.user_id is None:
        return True
    user = session.get(User, principal.user_id)
    return user is None or users.password_known(user)


def _offline_facts(session: Session, token: str | None, principal: Principal | None) -> dict:
    """Whether this session was opened without Saba Center, and until when that may last."""
    entry = _tokens.get(token or "")
    if entry is None or not entry.offline or principal is None or principal.user_id is None:
        return {"signed_in_offline": False, "offline_until": None}
    user = session.get(User, principal.user_id)
    return {
        "signed_in_offline": True,
        "offline_until": center.offline_until(user) if user is not None else None,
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
    dek = unwrap_key(WrappedKey.from_dict(row.value), passphrase)
    secret_box.unlock(dek)
    _ensure_recovery_wrap(session, row, passphrase, dek)
    return True


def reset_for_tests() -> None:
    global _failed_attempts
    _tokens.clear()
    _pending_logins.clear()
    _handoffs.clear()
    server_vault.reset_for_tests()
    _failures.clear()
    _lockouts.clear()
    _closures.clear()
    _failed_attempts = 0
    secret_box.lock()


def reset_device_sign_ins_for_tests() -> None:
    with _device_sign_ins_lock:
        _device_sign_ins.clear()
    _unclaimed_kept.clear()
    _unclaimed_people.clear()


def issue_token_for_tests(user: User | None = None) -> str:  # pragma: no cover - test helper
    return _issue_token(user=user)
