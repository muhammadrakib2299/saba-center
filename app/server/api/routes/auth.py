"""Sign in, sign out, the vault, and the second factor.

Two credentials, two jobs. The **passphrase** opens the vault for the process — it is the
access key to the machine's secrets and it stays exactly that. A **person** signs in with
their username or email and their own password, and that is what a session names.

An installation nobody has claimed yet still signs in with the passphrase alone, as it
always did; ``/auth/claim`` is how the first person becomes its owner (**D55**).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ...infra.models import User
from ...services import auth
from ..deps import (
    CSRF_HEADER,
    CSRF_VALUE,
    PENDING_COOKIE,
    SESSION_COOKIE,
    CsrfError,
    client_ip,
    db_session,
    require_permission,
    require_principal,
    user_agent,
)
from ..schemas import (
    ClaimRequest,
    LoginRequest,
    PinRequest,
    ProvePasswordRequest,
    RevokedOut,
    ScreenLockOut,
    SessionInfoOut,
    SessionOut,
    SetPinRequest,
    SetupRequest,
    TwoFactorConfirmRequest,
    TwoFactorGateRequest,
    TwoFactorSetupOut,
    TwoFactorStatusOut,
    TwoFactorVerifyRequest,
    UnlockRequest,
    VaultStepRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    # A session cookie, deliberately: the server's own sliding TTL decides when a session
    # ends. With ``max_age`` set at issue the browser dropped the cookie sixty minutes after
    # sign-in however active the person was — a run watched for an hour ended on the sign-in
    # screen — while the server-side expiry it was meant to mirror had been sliding all along.
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="strict",
        secure=False,  # loopback HTTP; flips with TLS when remote access is ever enabled
        path="/api",
    )
    response.delete_cookie(PENDING_COOKIE, path="/api")


def _prove_password(
    session: Session,
    request: Request,
    payload: TwoFactorGateRequest | SetPinRequest | ProvePasswordRequest | None,
) -> User | None:
    """A person's second factor — and, since D80, their screen PIN — changes only with
    their password in hand.

    Setting up a factor on a hijacked session locks the owner out of their own sign-in;
    turning one off strips the protection silently. Both used to need nothing but the
    session cookie — less than changing the password asks. The unclaimed installation's
    passphrase session has no password, and its factor stays as it was (D55).
    """
    user = _current_user(session, request)
    if user is None:
        return None
    from ...services import passwords

    given = (payload.password if payload is not None else None) or ""
    if not given or not passwords.verify_password(user.password_hash, given):
        raise auth.AuthError("Enter your password to change your second factor.")
    return user


def _set_pending(response: Response, pending_id: str) -> None:
    """The sign-in waiting for its code survives a refetch of /session through this."""
    response.set_cookie(
        PENDING_COOKIE,
        pending_id,
        httponly=True,
        samesite="strict",
        secure=False,
        path="/api",
        max_age=int(auth.PENDING_LOGIN_TTL.total_seconds()),
    )


def _guard_csrf(request: Request) -> None:
    if request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("This request is missing its origin header.")


def _state(
    session: Session,
    request: Request,
    *,
    token: str | None = None,
    pending_id: str | None = None,
) -> SessionOut:
    return SessionOut(
        **auth.status(
            session,
            token=token,
            client_ip=client_ip(request),
            user_agent=user_agent(request),
            pending_id=pending_id,
        )
    )


def _current_user(session: Session, request: Request) -> User | None:
    principal = request.state.principal
    if principal.user_id is None:
        return None
    return session.get(User, principal.user_id)


@router.get("/session", response_model=SessionOut)
def session_state(request: Request, session: Session = Depends(db_session)) -> SessionOut:
    return _state(
        session,
        request,
        token=request.cookies.get(SESSION_COOKIE),
        pending_id=request.cookies.get(PENDING_COOKIE),
    )


@router.post("/setup", response_model=SessionOut)
def setup(
    payload: SetupRequest,
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """First run only: choose the passphrase that protects the vault — and, given the owner
    fields, become its owner in the same breath.

    **Sent again, it finishes the job** (bugs.md §10). The vault is made and committed before
    the owner fields are judged, so a phone the claim rejects or an obvious PIN left a vault
    with nobody in it — and the form, sent back to fix the one field, met *"This vault already
    has a key"* on every try after. While nobody has claimed the installation, the same
    passphrase now opens the vault that was made and the claim goes ahead. That is what
    ``/unlock`` then ``/claim`` already allow, and a wrong passphrase counts against the same
    lockout as ``/unlock``.
    """
    _guard_csrf(request)
    if not payload.passphrase:
        return _set_up_without_a_vault_key(session, request, response, payload)
    finishing = (
        auth.is_initialised(session)
        and not auth.users_exist(session)
        and bool(payload.username and payload.email and payload.password)
    )
    if not finishing:
        auth.setup(session, payload.passphrase)
        session.commit()
    token = auth.unlock(
        session, payload.passphrase, client_ip=client_ip(request), user_agent=user_agent(request)
    )
    if payload.username and payload.email and payload.password:
        user, token = auth.claim_installation(
            session,
            username=payload.username,
            email=payload.email,
            phone=payload.phone or "",
            password=payload.password,
            full_name=payload.full_name or "",
            client_ip=client_ip(request),
            user_agent=user_agent(request),
        )
        # After the claim, deliberately: the session it just issued is meant to be usable,
        # and a first run that ends on its own lock screen is a joke at the operator's
        # expense. Every sign-in after this one starts locked (§217).
        if payload.pin:
            auth.set_screen_pin(session, user, payload.pin)
    if token:
        _set_cookie(response, token)
    return _state(session, request, token=token)


def _set_up_without_a_vault_key(
    session: Session, request: Request, response: Response, payload: SetupRequest
) -> SessionOut:
    """The first run as it is since D112: the owner, their PIN, and no vault key to choose.

    The app makes the vault with a recovery key of its own, makes the owner — whose copy of
    the vault's key is sealed under their password in the same breath — and hands the recovery
    key back in this one answer. Everything happens in one transaction, and the PIN is
    checked before anything is made, so a refused field leaves no vault behind to trip the
    next try over (the trap `bugs.md` §10 was).
    """
    if not (payload.username and payload.email and payload.password):
        raise auth.AuthError("Enter the owner's username, email and password.")
    if payload.pin:
        auth.check_pin(payload.pin)
    recovery_key = auth.create_vault(session)
    try:
        user, token = auth.claim_installation(
            session,
            username=payload.username,
            email=payload.email,
            phone=payload.phone or "",
            password=payload.password,
            full_name=payload.full_name or "",
            client_ip=client_ip(request),
            user_agent=user_agent(request),
        )
        if payload.pin:
            auth.set_screen_pin(session, user, payload.pin)
    except Exception:
        # The vault this made is rolled back with the request; its key must not outlive it
        # in memory, or the process would call a vault that does not exist open.
        auth.secret_box.lock()
        raise
    _set_cookie(response, token)
    answer = _state(session, request, token=token)
    answer.recovery_key = recovery_key
    return answer


@router.post("/unlock", response_model=SessionOut)
def unlock(
    request: Request,
    payload: UnlockRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The passphrase. Opens the vault for the process; signs a browser in only while the
    installation has no people yet."""
    _guard_csrf(request)
    token = auth.unlock(
        session, payload.passphrase, client_ip=client_ip(request), user_agent=user_agent(request)
    )
    if token:
        _set_cookie(response, token)
    # token is None when something more is owed: a second factor (unclaimed installation),
    # or a person's own sign-in. SessionOut says which.
    return _state(session, request, token=token or request.cookies.get(SESSION_COOKIE))


@router.post("/login", response_model=SessionOut)
def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """Username or email, and the password. The passphrase may ride along, or follow.

    Every attempt is written to ``login_events`` with the address and the device it came
    from; a wrong password counts toward the lockout and says only that the pair did not
    match. What comes back when the password is right is one of three things, and the
    pending cookie carries whichever it is: a session, ``vault_required`` (the vault is shut
    — ``/auth/vault`` next), or ``twofa_required`` (``/auth/2fa/verify`` next).
    """
    _guard_csrf(request)
    result = auth.login(
        session,
        identifier=payload.identifier,
        password=payload.password,
        passphrase=payload.passphrase,
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    return _finish(session, request, response, result)


@router.post("/vault", response_model=SessionOut)
def vault_step(
    request: Request,
    payload: VaultStepRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The passphrase, for a password already proven a moment ago (§216).

    The gate asks for one secret per screen: the password says who you are, and this opens
    the machine's secrets. Reached only with a ``vault``-stage pending id — its own or the
    cookie's — so a wrong passphrase is counted against the name behind it, as it always was.
    """
    _guard_csrf(request)
    result = auth.open_vault_for_login(
        session,
        payload.passphrase,
        pending_id=payload.pending_id or request.cookies.get(PENDING_COOKIE),
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    return _finish(session, request, response, result)


def _finish(
    session: Session, request: Request, response: Response, result: auth.LoginResult
) -> SessionOut:
    """A sign-in that got somewhere: in, or one step further along."""
    if result.token:
        _set_cookie(response, result.token)
        return _state(session, request, token=result.token)
    assert result.pending_id is not None
    _set_pending(response, result.pending_id)
    return _state(session, request, pending_id=result.pending_id)


@router.post("/2fa/verify", response_model=SessionOut)
def verify_2fa(
    request: Request,
    payload: TwoFactorVerifyRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The code step. Finishes a person's sign-in (``pending_id``), or — for an unclaimed
    installation — the passphrase unlock. A wrong code is counted; enough of them end the
    attempt."""
    _guard_csrf(request)
    pending_id = payload.pending_id or request.cookies.get(PENDING_COOKIE)
    token = auth.verify_2fa(
        session,
        payload.code,
        pending_id=pending_id if auth.users_exist(session) else None,
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    _set_cookie(response, token)
    return _state(session, request, token=token)


@router.post("/claim", response_model=SessionOut)
def claim(
    request: Request,
    payload: ClaimRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """Become the owner of an installation that has a vault and no people. Once."""
    _guard_csrf(request)
    _user, token = auth.claim_installation(
        session,
        username=payload.username,
        email=payload.email,
        phone=payload.phone,
        password=payload.password,
        full_name=payload.full_name or "",
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    _set_cookie(response, token)
    return _state(session, request, token=token)


@router.post("/logout", response_model=SessionOut)
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """End this browser's session. The vault locks with the last session, as it always has."""
    _guard_csrf(request)
    auth.logout(session, request.cookies.get(SESSION_COOKIE))
    # *Start over* on the gate is a logout with no session to end: what it is actually
    # throwing away is the half-finished sign-in behind the pending cookie. Deleting the
    # cookie alone left the proven-password record standing in memory for its full five
    # minutes.
    auth.discard_pending_login(request.cookies.get(PENDING_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/api")
    response.delete_cookie(PENDING_COOKIE, path="/api")
    return _state(session, request)


@router.post("/lock", response_model=SessionOut)
def lock(
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """Drop the key and end every session. Owners and admins; a legacy session may too."""
    _guard_csrf(request)
    token = request.cookies.get(SESSION_COOKIE)
    principal = auth.principal_for(token)
    if principal is not None and principal.screen_locked:
        # The curtain is drawn: a stranger at the desk can do nothing at all (D80), and
        # locking the vault — which signs every operator out mid-run — is not nothing.
        from ..deps import ScreenLocked

        raise ScreenLocked("This screen is locked. Enter your PIN to carry on.")
    if principal is not None and not principal.allows("vault.lock"):
        from ..deps import ForbiddenError

        raise ForbiddenError("Locking the vault ends everyone's session; ask an owner or admin.")
    if principal is None:
        # Not signed in, or a stale cookie: nothing to lock on anybody's behalf. This used to
        # call ``auth.lock(token)``, whose no-token branch ends **every** session and drops the
        # key — so a POST with no cookie at all, from any local process or a rebinding page,
        # signed the operators out mid-run and made the next settlement fail to decrypt. The
        # cookie goes; the vault and the other sessions are not this caller's to touch.
        response.delete_cookie(SESSION_COOKIE, path="/api")
        return _state(session, request)
    auth.lock_vault(session, actor=principal.username)
    response.delete_cookie(SESSION_COOKIE, path="/api")
    return _state(session, request)


# -------------------------------------------------------------- the screen lock


@router.post("/screen/lock", response_model=SessionOut)
def lock_screen(
    request: Request,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> SessionOut:
    """Cover this session's screen. Instant, and it asks nothing (**D80**).

    Not the vault lock: the process keeps the data key, the worker keeps running, and nobody
    else's session notices. Only this browser is shut out, and only until its PIN.
    """
    _guard_csrf(request)
    auth.lock_screen(session, request.cookies.get(SESSION_COOKIE))
    return _state(session, request, token=request.cookies.get(SESSION_COOKIE))


@router.post("/screen/unlock", response_model=SessionOut)
def unlock_screen(
    request: Request,
    payload: PinRequest,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The PIN — or the account password, for a PIN nobody remembers.

    No ``require_principal``: this is one of the three routes a covered screen may reach, and
    the token in the cookie is what it acts on. Five wrong tries of either kind end it.
    """
    _guard_csrf(request)
    auth.unlock_screen(
        session,
        request.cookies.get(SESSION_COOKIE),
        pin=payload.pin,
        password=payload.password,
    )
    return _state(session, request, token=request.cookies.get(SESSION_COOKIE))


@router.get("/screen/pin", response_model=ScreenLockOut)
def screen_pin_status(
    request: Request,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> ScreenLockOut:
    user = _current_user(session, request)
    return ScreenLockOut(
        pin_set=bool(user and user.screen_pin_hash),
        pin_set_at=user.screen_pin_set_at if user else None,
        locked=auth.screen_locked(request.cookies.get(SESSION_COOKIE)),
    )


@router.put("/screen/pin", response_model=ScreenLockOut)
def set_screen_pin(
    request: Request,
    payload: SetPinRequest,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> ScreenLockOut:
    """Choose or change the PIN, with the account password in hand — the same rule the second
    factor has, and for the same reason: a session found unattended must not be able to mint
    the secret that guards it."""
    _guard_csrf(request)
    user = _prove_password(session, request, payload)
    if user is None:
        from ..deps import ForbiddenError

        raise ForbiddenError("A PIN belongs to a person, and this session is not one.")
    auth.set_screen_pin(session, user, payload.pin)
    return ScreenLockOut(pin_set=True, pin_set_at=user.screen_pin_set_at, locked=False)


@router.delete("/screen/pin", response_model=ScreenLockOut)
def clear_screen_pin(
    request: Request,
    payload: ProvePasswordRequest,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> ScreenLockOut:
    """Give the PIN up. The rail's lock button goes back to offering to set one."""
    _guard_csrf(request)
    user = _prove_password(session, request, payload)
    if user is None:
        from ..deps import ForbiddenError

        raise ForbiddenError("A PIN belongs to a person, and this session is not one.")
    auth.clear_screen_pin(session, user)
    return ScreenLockOut(pin_set=False, pin_set_at=None, locked=False)


# ------------------------------------------------------------ the second factor


@router.get("/2fa", response_model=TwoFactorStatusOut)
def twofa_status(
    request: Request,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> TwoFactorStatusOut:
    user = _current_user(session, request)
    return TwoFactorStatusOut(
        enrolled=auth.twofa_enrolled(session, user),
        recovery_codes_left=auth.twofa_recovery_remaining(session, user),
    )


@router.post("/2fa/setup", response_model=TwoFactorSetupOut)
def setup_2fa(
    request: Request,
    payload: TwoFactorGateRequest | None = None,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> TwoFactorSetupOut:
    """Begin enrolment: a secret, its QR, and ten recovery codes shown once. Nothing is sealed
    until the person proves the code at /2fa/confirm. Per person: your factor is yours — and
    it starts with your password, so a session alone cannot enrol a phone you do not hold."""
    user = _prove_password(session, request, payload)
    pending_id, enrolment = auth.begin_2fa_enrolment(session, user=user)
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
    _principal: object = Depends(require_principal),
) -> TwoFactorStatusOut:
    user = _current_user(session, request)
    auth.confirm_2fa_enrolment(session, payload.pending_id, payload.code, user=user)
    return TwoFactorStatusOut(
        enrolled=True, recovery_codes_left=auth.twofa_recovery_remaining(session, user)
    )


@router.post("/2fa/disable", response_model=TwoFactorStatusOut)
def disable_2fa(
    request: Request,
    payload: TwoFactorGateRequest | None = None,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> TwoFactorStatusOut:
    """Turn the factor off — with the password, because this is the one call that makes a
    stolen password enough on its own."""
    user = _prove_password(session, request, payload)
    auth.disable_2fa(session, user=user, actor=request.state.principal.username)
    return TwoFactorStatusOut(enrolled=False, recovery_codes_left=None)


# ------------------------------------------------------------------ sessions


@router.get("/sessions", response_model=list[SessionInfoOut])
def my_sessions(
    request: Request,
    _principal: object = Depends(require_principal),
) -> list[SessionInfoOut]:
    """Every live session of the person asking — this one marked. Facts from memory, never
    invented: the address and the device each one signed in with."""
    principal = request.state.principal
    if principal.user_id is None:
        return []
    return [
        SessionInfoOut(**row)
        for row in auth.sessions_for(principal.user_id, current_token=principal.token)
    ]


@router.post("/sessions/revoke-others", response_model=RevokedOut)
def revoke_other_sessions(
    request: Request,
    session: Session = Depends(db_session),
    _principal: object = Depends(require_principal),
) -> RevokedOut:
    """Sign out everywhere else. This browser keeps its session."""
    principal = request.state.principal
    if principal.user_id is None:
        return RevokedOut(revoked=0)
    count = auth.revoke_sessions(principal.user_id, except_token=principal.token)
    auth.flush_closures(session)
    return RevokedOut(revoked=count)


# Kept importable by name for the vault-lock permission gate on the rail.
_ = require_permission
