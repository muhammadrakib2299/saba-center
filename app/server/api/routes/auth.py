"""Unlock, lock, and session state."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ...config import get_settings
from ...services import auth
from ..deps import CSRF_HEADER, CSRF_VALUE, SESSION_COOKIE, CsrfError, db_session
from ..schemas import SessionOut, UnlockRequest

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="strict",
        secure=False,  # loopback HTTP; flips with TLS when remote access is ever enabled
        path="/api",
        max_age=get_settings().session_ttl_minutes * 60,
    )


def _guard_csrf(request: Request) -> None:
    if request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("This request is missing its origin header.")


@router.get("/session", response_model=SessionOut)
def session_state(request: Request, session: Session = Depends(db_session)) -> SessionOut:
    return SessionOut(
        **auth.status(
            session,
            token=request.cookies.get(SESSION_COOKIE),
            client_ip=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", ""),
        )
    )


@router.post("/setup", response_model=SessionOut)
def setup(
    payload: UnlockRequest,
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """First run only: choose the passphrase that protects the vault."""
    _guard_csrf(request)
    auth.setup(session, payload.passphrase)
    session.commit()
    token = auth.unlock(session, payload.passphrase)
    _set_cookie(response, token)
    return SessionOut(**auth.status(session, token=token))


@router.post("/unlock", response_model=SessionOut)
def unlock(
    payload: UnlockRequest,
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    _guard_csrf(request)
    token = auth.unlock(session, payload.passphrase)
    _set_cookie(response, token)
    return SessionOut(**auth.status(session, token=token))


@router.post("/lock", response_model=SessionOut)
def lock(
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    _guard_csrf(request)
    auth.lock(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/api")
    return SessionOut(**auth.status(session))
