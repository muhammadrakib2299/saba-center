"""Unlock, lock, and session state."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ...config import get_settings
from ...services import auth
from ..deps import (
    CSRF_HEADER,
    CSRF_VALUE,
    SESSION_COOKIE,
    CsrfError,
    db_session,
    require_operator,
)
from ..schemas import (
    SessionOut,
    TwoFactorConfirmRequest,
    TwoFactorRequest,
    TwoFactorSetupOut,
    TwoFactorStatusOut,
    UnlockRequest,
)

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
    if token:
        _set_cookie(response, token)
    return SessionOut(**auth.status(session, token=token))


@router.post("/unlock", response_model=SessionOut)
def unlock(
    request: Request,
    payload: UnlockRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    _guard_csrf(request)
    token = auth.unlock(session, payload.passphrase)
    if token:
        _set_cookie(response, token)
    # token is None when a second factor is required: the vault is open, the browser is not
    # in yet, and SessionOut carries twofa_required so the screen shows the code step.
    return SessionOut(
        **auth.status(
            session,
            token=token or request.cookies.get(SESSION_COOKIE),
            client_ip=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", ""),
        )
    )


@router.post("/2fa/verify", response_model=SessionOut)
def verify_2fa(
    request: Request,
    payload: TwoFactorRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The code step. Callable without a session (like unlock) but only while the vault is
    open from a passphrase; a wrong code is counted and eventually re-locks the vault."""
    _guard_csrf(request)
    token = auth.verify_2fa(session, payload.code)
    _set_cookie(response, token)
    return SessionOut(
        **auth.status(
            session,
            token=token,
            client_ip=request.client.host if request.client else "",
            user_agent=request.headers.get("user-agent", ""),
        )
    )


@router.get("/2fa", response_model=TwoFactorStatusOut)
def twofa_status(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> TwoFactorStatusOut:
    return TwoFactorStatusOut(
        enrolled=auth.twofa_enrolled(session),
        recovery_codes_left=auth.twofa_recovery_remaining(session),
    )


@router.post("/2fa/setup", response_model=TwoFactorSetupOut)
def setup_2fa(
    request: Request,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TwoFactorSetupOut:
    """Begin enrolment: a secret, its QR, and ten recovery codes shown once. Nothing is sealed
    until the operator proves the code at /2fa/confirm."""
    _guard_csrf(request)
    pending_id, enrolment = auth.begin_2fa_enrolment(session)
    return TwoFactorSetupOut(
        pending_id=pending_id,
        secret=enrolment.secret,
        uri=enrolment.uri,
        qr_svg=enrolment.svg,
        recovery_codes=list(enrolment.recovery_codes),
    )


@router.post("/2fa/confirm", response_model=TwoFactorStatusOut)
def confirm_2fa(
    request: Request,
    payload: TwoFactorConfirmRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TwoFactorStatusOut:
    _guard_csrf(request)
    auth.confirm_2fa_enrolment(session, payload.pending_id, payload.code)
    return TwoFactorStatusOut(
        enrolled=True, recovery_codes_left=auth.twofa_recovery_remaining(session)
    )


@router.post("/2fa/disable", response_model=TwoFactorStatusOut)
def disable_2fa(
    request: Request,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TwoFactorStatusOut:
    _guard_csrf(request)
    auth.disable_2fa(session)
    return TwoFactorStatusOut(enrolled=False, recovery_codes_left=None)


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
