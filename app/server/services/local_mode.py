"""Local mode: signing in on this PC while the sign-in server is closed (**D261**).

The app has no accounts of its own (**D115**): the sign-in server checks the email, the password
and the authenticator code, and the seven days without it are for somebody who has signed in on
this PC before. On 2026-12-22 the server was switched off over a bill, and on a new PC nobody
could come in at all.

So ``start.bat`` may start the app in local mode. The app then answers its own questions to the
sign-in server (``infra.center.answer_here``), and nothing else about a sign-in changes: the
lockout, the vault, the recovery key, the PIN and the log are what they always are.

* **On a PC with nobody yet**, the first person becomes its owner, with the email and password
  they choose. With the email of their Saba MoBeLa account, the same person signs in through the
  server when it is back, and everything here stays theirs.
* **After that**, whoever is in this PC's list signs in with the password it last knew. Nobody
  is added: people come from the website.

**When** (:func:`begin`). Only while the sign-in server does not answer: it is asked as the
app starts, and when it answers, it is the one that checks, whatever was asked for.
``when-closed``, what a click on ``start.bat`` asks: only where the server has never vouched for
anybody -- nobody has signed in here, or only in local mode. Where it has, its seven days stand,
because whom a team manager switches off on the website must not come back by pulling a cable
out. ``always``, what ``start.bat local`` asks: there as well. Never in the installed app, which
is a team member's, and never on a server.

What it costs is the authenticator code: the website holds it, so a password is enough here. And
it vouches for nobody: the seven days are still counted from the server's own last word, and a
sign-in kept in local mode ends when the server is back.
"""

from __future__ import annotations

import json
import secrets
import sys

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import ValidationError
from ..infra import center as gateway
from ..infra.db import session_scope
from ..infra.logging import get_logger
from ..infra.models import AuditEvent, User
from . import passwords, users

log = get_logger("local_mode")

NEVER = "never"
WHEN_CLOSED = "when-closed"
ALWAYS = "always"
MODES = (NEVER, WHEN_CLOSED, ALWAYS)

#: How a person made here is written down (``user.created``, ``auth.login``).
VIA = "local_mode"

#: How long the sign-in server is waited for before it is called closed. Twice where the answer
#: decides who becomes this PC's owner: one lost packet must not.
TRIES_SECONDS = (4.0, 6.0)

#: A token of local mode's own: whose it is. It never leaves this process but sealed in the vault.
_TOKEN = gateway.MADE_HERE
_TOKEN_SECONDS = 3600

_active = False
_asked = NEVER


def active() -> bool:
    """Whether this run of the app checks its sign-ins itself."""
    return _active


def asked() -> str:
    """What ``start.bat`` asked for on this run: one of :data:`MODES`."""
    return _asked


def is_ours(token: str) -> bool:
    """Whether a token kept for somebody is one local mode made, not the sign-in server's."""
    return bool(_TOKEN.match(token or ""))


def begin(mode: str) -> list[str]:
    """Decide where people sign in for this run, and say it: the lines for the window.

    Asked once, by ``serve``, before the app answers anybody."""
    global _asked
    settings = get_settings()
    if (
        mode not in (WHEN_CLOSED, ALWAYS)
        or settings.server_mode
        or settings.installed_app
        or getattr(sys, "frozen", False)
    ):
        return []
    _asked = mode
    with session_scope() as session:
        nobody_yet = users.count_users(session) == 0
        ours_alone = nobody_yet or _made_here(session)

    # Twice where the answer decides who becomes this PC's owner: one lost packet must not.
    tries = TRIES_SECONDS if nobody_yet else TRIES_SECONDS[:1]
    if any(gateway.answers(timeout=timeout) for timeout in tries):
        if mode == ALWAYS:
            return _said(
                "[i] The sign-in server answers, so people sign in through it as usual: email,",
                "password and the code from the authenticator. Local mode is for when it is",
                "closed.",
            )
        if nobody_yet or not ours_alone:
            return _said(
                "    Sign in with your Saba MoBeLa account: email, password and the code from",
                "your authenticator.",
            )
        return _said(
            "[i] The sign-in server answers again. Sign in with your Saba MoBeLa account: email,",
            "password and the code from your authenticator. With the same email, everything",
            "on this PC stays yours.",
        )
    if mode == ALWAYS or ours_alone:
        return _on(nobody_yet)
    return _said(
        "[!] The sign-in server does not answer. Whoever signed in on this PC in the last",
        f"{gateway.OFFLINE_DAYS} days can still sign in, with their email and password. To sign in here",
        "without it for longer, close this window and run:  start.bat local",
    )


def end() -> None:
    """The sign-in server is asked again."""
    global _active, _asked
    _active = False
    _asked = NEVER
    gateway.answer_here(None)


def _on(nobody_yet: bool) -> list[str]:
    global _active
    _active = True
    gateway.answer_here(_ThisPC())
    log.warning("local_mode.on", new=nobody_yet)
    why = "[i] The sign-in server does not answer, so this PC checks the sign-in itself:"
    if nobody_yet:
        return _said(
            why,
            "local mode. Nobody has signed in here yet: choose the email and password you",
            "will use. With the email of your Saba MoBeLa account, everything on this PC",
            "stays yours when the server is back.",
        )
    return _said(
        why,
        "local mode. Sign in with the email and password you use on this PC. No code is",
        "asked.",
    )


def _said(first: str, *rest: str) -> list[str]:
    return [f"  {first}", *(f"      {line}" for line in rest), ""]


def _made_here(session: Session) -> bool:
    """Everybody on this PC came in through local mode, and the sign-in server has answered for
    none of them since (``center_contact_at``, which only its own word sets).

    *Made in local mode* is read from the record of how each person was made: somebody who was
    on this PC before and whom the server never vouched for -- an account from before D115 --
    does not come back because it is closed."""
    people = session.execute(
        select(User.id, User.center_contact_at).where(User.deleted_at.is_(None))
    ).all()
    if not people or any(contact is not None for _, contact in people):
        return False
    made = session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == "user.created",
            AuditEvent.entity_type == "user",
            AuditEvent.entity_id.in_([str(user_id) for user_id, _ in people]),
        )
    )
    here = {event.entity_id for event in made if (event.after or {}).get("via") == VIA}
    return here == {str(user_id) for user_id, _ in people}


class _ThisPC(httpx.BaseTransport):
    """The sign-in server's part of a sign-in, played on this PC from its own list of people.

    In this process, in the network's place: there is no port for another program to ask. It only
    reads -- the caller is in the middle of a transaction of its own, which does the writing."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rpartition("/api/v1/center")[2]
        body = _json(request.read())
        held = request.headers.get("authorization", "").rpartition(" ")[2]
        match f"{request.method} {path}":
            case "POST /desktop/sign-in":
                return _sign_in(str(body.get("email") or ""), str(body.get("password") or ""))
            case "POST /token/refresh" if _TOKEN.match(str(body.get("refresh_token") or "")):
                return _still(str(body["refresh_token"]), renew=True)
            case "GET /me" if _TOKEN.match(held):
                return _still(held, renew=False)
            case "POST /sign-out" if _TOKEN.match(held):
                return httpx.Response(204)
        # The website's own to answer -- its clients, its updates, a token it gave: with it
        # closed there is no answer, and nobody makes one up here.
        raise httpx.ConnectError("local mode: the sign-in server is not asked", request=request)


def _json(content: bytes) -> dict:
    try:
        body = json.loads(content or b"{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _refused(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


def _sign_in(email: str, password: str) -> httpx.Response:
    with session_scope() as session:
        if users.count_users(session) == 0:
            try:
                email = users.normalise_email(email)
                passwords.check_policy(password, email=email)
            except ValidationError as exc:
                return _refused(422, "LOCAL_MODE", exc.message)
            # Nobody yet, so nobody to name: the id is the person's once their row is made, and
            # theirs is the first and only one (`auth._nobody_linked_yet`).
            return _signed_in(email, None, None)
        user = users.find_by_identifier(session, email)
        # Verified even for a stranger, so that a wrong name takes as long as a wrong password.
        right = passwords.verify_password(user.password_hash if user else None, password)
        if user is None or not right:
            return _refused(401, "INVALID_CREDENTIALS", "The email and password do not match.")
        return _signed_in(user.email, user.full_name, user.id)


def _still(token: str, *, renew: bool) -> httpx.Response:
    """May they still? This PC's own switch is the only one there is here."""
    user_id = int(_TOKEN.match(token)[1])  # type: ignore[index]
    with session_scope() as session:
        user = session.get(User, user_id) if user_id else _the_only_one(session)
        if user is None or user.deleted_at is not None or not user.active:
            return _refused(403, "FORBIDDEN", "This account has been switched off on this PC.")
        if renew:
            return httpx.Response(200, json=_tokens(user.id))
        return httpx.Response(200, json={"member": _member(user.email, user.full_name)})


def _the_only_one(session: Session) -> User | None:
    """The first person's token was made before their row was (``local-0-``)."""
    return session.scalar(select(User).where(User.deleted_at.is_(None)).order_by(User.id).limit(1))


def _signed_in(email: str, name: str | None, user_id: int | None) -> httpx.Response:
    return httpx.Response(200, json={**_tokens(user_id), "member": _member(email, name)})


def _member(email: str, name: str | None) -> dict:
    return {"email": email, "display_name": name, "account_id": None}


def _tokens(user_id: int | None) -> dict:
    whose = f"local-{user_id or 0}-"
    return {
        "access_token": whose + secrets.token_urlsafe(24),
        "refresh_token": whose + secrets.token_urlsafe(24),
        "expires_in": _TOKEN_SECONDS,
    }
