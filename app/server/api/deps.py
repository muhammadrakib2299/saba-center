"""Request-scoped dependencies: the session, the person, the permission, and the CSRF guard.

The app binds to loopback, but "localhost" is not a security boundary: any page the
operator's browser loads can reach ``127.0.0.1``. So mutating requests need both a
session cookie (``SameSite=Strict``) and a custom header, and the ``Host`` must be
loopback — together that defeats classic CSRF and DNS rebinding (T5).

Three dependencies, in order of how much they ask:

* :func:`require_operator` — *anyone signed in*. Returns the actor's name, which is what
  every route that existed before people took as ``actor: str``. Unchanged shape, so a
  hundred routes did not need touching to learn who was calling.
* :func:`require_principal` — the same person, as a :class:`~app.server.services.auth.Principal`
  with their role and resolved permissions.
* :func:`require_permission` — the same, refused with a 403 unless they hold the key.
  Every route that changes something consequential carries one; the browser's own idea of
  what to draw is never what decides.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..domain.errors import AppError, LockedError
from ..infra.db import get_session_factory, utcnow
from ..services import app_settings, auth
from ..services.auth import Principal

SESSION_COOKIE = "tgsell_session"
PENDING_COOKIE = "tgsell_pending"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "tg-sell"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}

#: Where a person whose password must be changed may still go: their own sign-in, their own
#: account page, and the health poll the shell draws its frame from. Everything else answers
#: 403 until the password is new.
_PASSWORD_CHANGE_ALLOWED = ("/api/v1/auth/", "/api/v1/me", "/api/v1/health")


def db_session() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def settings_dep() -> Settings:
    return get_settings()


def stale_before() -> object:
    return utcnow() - timedelta(days=int(app_settings.value("verification_stale_days")))


class CsrfError(AppError):
    code = "request.csrf"
    http_status = 403
    title = "That request was blocked"


class ForbiddenError(AppError):
    code = "auth.forbidden"
    http_status = 403
    title = "Not allowed"


class PasswordChangeRequired(AppError):
    code = "auth.password_change_required"
    http_status = 403
    title = "Change your password first"


def host_of(header: str | None) -> str:
    """The name in a ``Host`` header without its port. ``[::1]:8765`` keeps its brackets.

    ``rsplit(":", 1)`` was the old reading, and it turned a bare ``[::1]`` into ``[``: the
    IPv6 loopback in the allow-list could never match itself.
    """
    value = (header or "").strip()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        return value[: end + 1] if end != -1 else value
    return value.split(":", 1)[0]


def host_allowed(header: str | None) -> bool:
    """Is this request addressed to a name this machine answers on?

    An absent ``Host`` is refused too: every browser and every real client sends one, and a
    request without it is not one of the operator's.

    There is no way to turn this off. ``allow_remote`` used to do exactly that, over plain
    HTTP, and it was removed rather than gated on TLS (§193): the vault's key is unwrapped from
    a passphrase held by one machine and the session cookie is not ``secure``, so there is
    nothing to gate it *on*. Remote access is a different product, not a boolean.
    """
    return host_of(header) in ALLOWED_HOSTS


def _check_host(request: Request) -> None:
    if not host_allowed(request.headers.get("host")):
        raise CsrfError(
            "This app only answers on 127.0.0.1. A request arrived with a different host header."
        )


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")


def require_operator(request: Request) -> str:
    """Any authenticated call. Returns the actor's name — the username, or ``operator``
    for the passphrase-only session of an installation nobody has claimed."""
    _check_host(request)
    token = request.cookies.get(SESSION_COOKIE)
    principal = auth.principal_for(token)
    if principal is None:
        raise LockedError("You are not signed in. Sign in to continue.")
    mutating = request.method not in ("GET", "HEAD", "OPTIONS")
    if mutating and request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("This request is missing its origin header.")
    if principal.must_change_password and not request.url.path.startswith(_PASSWORD_CHANGE_ALLOWED):
        raise PasswordChangeRequired(
            "You are signed in with a temporary password. Choose a new one on your account "
            "page before doing anything else."
        )
    request.state.principal = principal
    return principal.username


def require_principal(request: Request, _: str = Depends(require_operator)) -> Principal:
    return request.state.principal


def require_claimed(principal: Principal = Depends(require_principal)) -> Principal:
    """A person, not the passphrase alone.

    A passphrase-only session holds every key (**D55** keeps the unclaimed installation
    usable), which let it create people. A member created that way made ``users_exist()``
    true with no owner behind it: the legacy sessions stayed open, the installation-wide
    second factor never moved, and ``/auth/claim`` then refused — an installation nobody
    owns and nobody can claim. The people routes are the owner's; the banner says how to
    become one.
    """
    if principal.kind == "legacy":
        raise ForbiddenError(
            "Create the owner account first — the banner at the top of the page — and manage "
            "people as that owner."
        )
    return principal


def require_permission(*keys: str):
    """Refuse the call unless the person holds every key named. The message says which."""

    def dependency(principal: Principal = Depends(require_principal)) -> Principal:
        missing = [key for key in keys if not principal.allows(key)]
        if missing:
            from ..services import permissions

            labels = ", ".join(
                permissions.BY_KEY[key].label if key in permissions.BY_KEY else key
                for key in missing
            )
            raise ForbiddenError(
                f"Your role cannot do this. It needs: {labels}. Ask an owner for the permission."
            )
        return principal

    return dependency


def require_role(*roles: str):
    """Role seam, kept for callers that ask by role rather than by permission."""

    def dependency(principal: Principal = Depends(require_principal)) -> str:
        if roles and principal.role not in roles and principal.kind != "legacy":
            raise ForbiddenError("Your role cannot perform this action.")
        return principal.role

    return dependency
