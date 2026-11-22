"""Sign-ins this PC was asked to keep (**D208**): *Keep me signed in*.

The owner, 2026-11-22: *"if user login successfully then if the app user close then reopen the
app then need again login, with all details … need save cookies or sessions so that user will
don't need login lots of time."*

A session is a token in memory, and the vault shuts with the last one. That is the rule a PC
holding credentials wants while somebody is away from it — and it meant that every time the app
was closed and opened again it asked for the email, the password and the authenticator code. A
kept sign-in is what stands in for those three the next time: the same person comes back with
the PIN they chose (or their password), for as long as the row lasts.

**What is kept, and where.**

* *In the app's window:* a random token, in a cookie of its own (``HttpOnly``, sent to the
  sign-in routes and to nothing else), which the window keeps across a restart.
* *Here:* the token's SHA-256, to find the row by, and the vault's key wrapped under the token
  and this PC's pepper (``secrets.seal_for_a_kept_sign_in``). The token itself is never written.

So neither half opens anything alone: a copy of the data folder holds no token, and the cookie
taken to another PC meets another pepper. **What it costs**, said where it is decided
(``docs/DECISIONS.md``, D208): whoever can use this Windows account — its files, its keyring and
the window's own cookies — can open the vault without the password, which before this nobody
could. The PIN stops the person at the keyboard; it is not what the copy is sealed under.
Hence asked for on the form, by a tick, and never made otherwise.

**What it does not do.** It does not keep a *session*: nothing is signed in while the app is
closed, and the vault is shut. It does not outlive the sign-in server's word: a kept sign-in
coming back is asked about first (``auth.resume``), so a member switched off, or one whose
password was changed, is not let in by a cookie. And it is a PC's: the copy on a server keeps
none (:func:`offered`).

This module is the rows — made, found, ended. Whether somebody comes in on one is
:func:`app.server.services.auth.resume`'s to decide.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets as pysecrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.user_agents import parse_user_agent
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import KeptSignIn, User
from ..infra.secrets import open_for_a_kept_sign_in, seal_for_a_kept_sign_in, secret_box
from . import app_settings, audit

log = get_logger("kept_sign_ins")

#: ``secrets.token_urlsafe(32)``: 256 random bits, 43 characters. Anything else in the cookie is
#: not a token this app made, and is not looked up.
_TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def offered() -> bool:
    """Whether this installation keeps sign-ins at all: a PC does, the copy on a server does
    not. There a browser already signed in at the website is vouched for (**D128**), and the
    server opens its own vault where it was told to (**D129**)."""
    return not get_settings().server_mode


def lifetime() -> timedelta:
    """How long a kept sign-in lasts, from the sign-in that gave the password and the code."""
    return timedelta(days=int(app_settings.value("kept_sign_in_days")))


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _shaped(token: str | None) -> str | None:
    token = (token or "").strip()
    return token if _TOKEN_SHAPE.match(token) else None


def keep(session: Session, user: User, *, ip: str = "", user_agent: str = "") -> str | None:
    """Keep the sign-in ``user`` has just made, and hand back its token — **once**.

    The vault must be open: the copy of its key is made from the key in memory. ``None`` where
    nothing is kept — on a server, or with the vault shut — and the caller sets no cookie.
    """
    if not offered() or not secret_box.unlocked:
        return None
    token = pysecrets.token_urlsafe(32)
    now = utcnow()
    session.add(
        KeptSignIn(
            user_id=user.id,
            token_hash=_hash(token),
            key_copy=seal_for_a_kept_sign_in(secret_box.key_to_wrap(), token),
            created_at=now,
            expires_at=now + lifetime(),
            ip=(ip or "")[:64],
            device=parse_user_agent(user_agent).label[:80],
        )
    )
    # That it was kept, by whom and until when. Never the token.
    audit.record(
        session,
        action="auth.sign_in_kept",
        actor=user.username,
        entity_type="user",
        entity_id=user.id,
        after={"until": (now + lifetime()).isoformat(), "ip": ip},
    )
    return token


def find(session: Session, token: str | None) -> KeptSignIn | None:
    """The kept sign-in this token names, while it lasts — or ``None``. Reads, and nothing else:
    a row past its day is left for :func:`prune`."""
    token = _shaped(token)
    if token is None or not offered():
        return None
    row = session.scalar(select(KeptSignIn).where(KeptSignIn.token_hash == _hash(token)))
    if row is None or row.expires_at <= utcnow():
        return None
    return row


def key_of(row: KeptSignIn, token: str) -> bytes | None:
    """The vault's key from this kept sign-in's copy, or ``None`` where it opens nothing: the
    data folder was moved to another PC, or the copy was damaged."""
    return open_for_a_kept_sign_in(dict(row.key_copy or {}), token)


def is_the_key_in_use(dek: bytes) -> bool:
    """Whether ``dek`` is the key the open vault holds. A copy made before the vault was given
    a new key opens to the old one, and must not be taken for a way in."""
    return secret_box.unlocked and hmac.compare_digest(dek, secret_box.key_to_wrap())


def forget(session: Session, token: str | None, *, reason: str = "signed_out") -> bool:
    """End the kept sign-in this token names: signing out, or five wrong PINs. ``True`` when
    there was one."""
    token = _shaped(token)
    if token is None:
        return False
    row = session.scalar(select(KeptSignIn).where(KeptSignIn.token_hash == _hash(token)))
    if row is None:
        return False
    _ended(session, [row], reason=reason)
    return True


def forget_person(
    session: Session, user_id: int, *, except_token: str | None = None, reason: str = "revoked"
) -> int:
    """End every kept sign-in of one person — all of them, or all but this window's. What a
    sign-out everywhere else, a deactivation, or the sign-in server's *no* does."""
    keep_hash = _hash(except_token) if _shaped(except_token) else None
    rows = [
        row
        for row in session.scalars(select(KeptSignIn).where(KeptSignIn.user_id == user_id))
        if row.token_hash != keep_hash
    ]
    _ended(session, rows, reason=reason)
    return len(rows)


def forget_everybody(session: Session, *, reason: str = "vault_locked") -> int:
    """End every kept sign-in there is. *Lock the vault* means the next person in gives their
    password and code: a PIN must not be what opens it again."""
    rows = list(session.scalars(select(KeptSignIn)))
    _ended(session, rows, reason=reason)
    return len(rows)


def prune(session: Session) -> int:
    """Remove what has run out. Nothing reads a row past its day; this only tidies."""
    result = session.execute(delete(KeptSignIn).where(KeptSignIn.expires_at <= utcnow()))
    return int(result.rowcount or 0)


def _ended(session: Session, rows: list[KeptSignIn], *, reason: str) -> None:
    for row in rows:
        user = session.get(User, row.user_id)
        audit.record(
            session,
            action="auth.kept_sign_in_ended",
            actor=user.username if user is not None else None,
            entity_type="user",
            entity_id=row.user_id,
            after={"reason": reason},
        )
        session.delete(row)
    if rows:
        session.flush()
        log.info("auth.kept_sign_in_ended", reason=reason, count=len(rows))
