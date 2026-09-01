"""Request-scoped dependencies: the session, the operator, and the CSRF guard.

The app binds to loopback, but "localhost" is not a security boundary: any page the
operator's browser loads can reach ``127.0.0.1``. So mutating requests need both a
session cookie (``SameSite=Strict``) and a custom header, and the ``Host`` must be
loopback — together that defeats classic CSRF and DNS rebinding (T5).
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

SESSION_COOKIE = "tgsell_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "tg-sell"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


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


def _check_host(request: Request) -> None:
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    if get_settings().allow_remote:
        return
    if host and host not in ALLOWED_HOSTS:
        raise CsrfError(
            "This app only answers on 127.0.0.1. A request arrived with a different host header."
        )


def require_operator(request: Request) -> str:
    """Any authenticated call. Returns the role — the seam for P2's viewer/admin."""
    _check_host(request)
    token = request.cookies.get(SESSION_COOKIE)
    if not auth.touch(token):
        raise LockedError("The vault is locked. Unlock it to continue.")
    mutating = request.method not in ("GET", "HEAD", "OPTIONS")
    if mutating and request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("This request is missing its origin header.")
    return "operator"


def require_role(*roles: str):
    """Role seam. One role ships; the check exists so adding more is not a refactor."""

    def dependency(role: str = Depends(require_operator)) -> str:
        if roles and role not in roles:
            raise AppError(
                "Your role cannot perform this action.", code="auth.forbidden", http_status=403
            )
        return role

    return dependency
