"""Sign in, sign out, the vault, and the screen lock.

A **person** signs in with their Saba MoBeLa account — email, password and authenticator code,
checked by Saba Center (**D115**) — and that is what a session names. Their password opens the
vault through their own copy of its key (**D112**); when it cannot, the recovery key or their
previous password does, once, at ``/auth/vault``.

There is no sign-up here, no installation to claim and no second factor of the app's own: the
first person Saba Center signs in on a new PC is its owner, and the code is the account's.

On a server there is a second way to the same session (**D128**): somebody already signed in
at the website is sent there and comes back vouched for (``/auth/handoff/start`` and
``/callback``). It finds or makes the person as the form does, with no password known for
somebody it makes; it opens no vault and makes none — the form does both.

**The form is two steps** (**D207**): ``/auth/login`` with no code checks the password and
answers ``code_required``; the form asks for the code and sends all three.

**On a PC a sign-in can be kept** (**D208**): *Keep me signed in* leaves a cookie of its own
in the app's window and a row here, and ``/auth/resume`` brings the same person back with
their PIN after the app was closed — once the sign-in server has been asked again.
"""

from __future__ import annotations

import secrets as pysecrets
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ...config import get_settings
from ...domain.errors import ConflictError, NotFoundError
from ...infra.models import User
from ...infra.secrets import secret_box
from ...services import auth, installation_vault, kept_sign_ins, local_mode
from ..deps import (
    CSRF_HEADER,
    CSRF_VALUE,
    PENDING_COOKIE,
    SESSION_COOKIE,
    CsrfError,
    client_ip,
    db_session,
    is_public,
    pc_only,
    require_claimed,
    require_permission,
    require_principal,
    user_agent,
)
from ..schemas import (
    DeviceClaimIn,
    DeviceStartIn,
    DeviceStartOut,
    DeviceStatusOut,
    LoginRequest,
    PinRequest,
    ProvePasswordRequest,
    RecoveryKeyOut,
    RecoveryKeySavedRequest,
    ResumeRequest,
    RevokedOut,
    ScreenLockOut,
    SessionInfoOut,
    SessionOut,
    SetPinRequest,
    TwoFactorGateRequest,
    VaultStepRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])

#: The cookie a kept sign-in lives in (**D208**). Its own name and its own path: it rides on
#: the sign-in routes — reading the session, coming back, signing in and out — and on nothing
#: else this app is ever sent. A secret that lasts a month is not attached to every request
#: for a price or a page of stock.
KEPT_COOKIE = "tgsell_kept"
KEPT_PATH = "/api/v1/auth"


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
        secure=_over_https(),
        path="/api",
    )
    response.delete_cookie(PENDING_COOKIE, path="/api")


def _over_https() -> bool:
    """On a PC the app is plain HTTP on 127.0.0.1 and a ``Secure`` cookie would never be sent
    back. On a server (**D125**) it is HTTPS only, and the cookie — which *is* the session —
    must not travel any other way."""
    return get_settings().server_mode


def _settle_kept(request: Request, response: Response, kept_token: str | None) -> None:
    """After a sign-in on the form: this window's kept sign-in is the new one, or none.

    Unlike the session's, this cookie has an age — the whole point of it is to still be there
    when the app is opened again — and the age is the kept sign-in's own, so the window
    forgets it no later than the row stops being honoured. A window that held one and was
    given none loses it; one that never held any is sent nothing about it.
    """
    if kept_token:
        response.set_cookie(
            KEPT_COOKIE,
            kept_token,
            httponly=True,
            samesite="strict",
            secure=_over_https(),
            path=KEPT_PATH,
            max_age=int(kept_sign_ins.lifetime().total_seconds()),
        )
    elif request.cookies.get(KEPT_COOKIE):
        response.delete_cookie(KEPT_COOKIE, path=KEPT_PATH)


def _prove_password(
    session: Session,
    request: Request,
    payload: TwoFactorGateRequest | SetPinRequest | ProvePasswordRequest | None,
    *,
    to: str = "change your second factor",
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
    from ...services import users

    if not users.password_known(user):
        # Came in from the website and never signed in on the form here (D128): there is no
        # password to check, and "wrong password" would be a lie that sends them round in a
        # circle. What to do instead, in words.
        raise auth.AuthError(users.NO_PASSWORD_YET)
    given = (payload.password if payload is not None else None) or ""
    if not given:
        raise auth.AuthError(f"Enter your password to {to}.")
    # Counted and written down as a sign-in's password is, and the try that reaches the limit
    # locks this screen or ends this session (the vault review's A10).
    auth.prove_password_again(
        session,
        user,
        given,
        token=request.state.principal.token,
        kept_token=request.cookies.get(KEPT_COOKIE),
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    return user


def _set_pending(response: Response, pending_id: str) -> None:
    """The sign-in waiting at the vault step survives a refetch of /session through this, for
    as long as it waits (``auth.PENDING_LOGIN_TTL``)."""
    response.set_cookie(
        PENDING_COOKIE,
        pending_id,
        httponly=True,
        samesite="strict",
        secure=_over_https(),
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
    answer = SessionOut(
        **auth.status(
            session,
            token=token,
            client_ip=client_ip(request),
            user_agent=user_agent(request),
            pending_id=pending_id,
            kept_token=request.cookies.get(KEPT_COOKIE),
        )
    )
    # A PC where somebody has signed in before and this installation can open the vault itself
    # (**D210**). Said to anyone who can reach the page: it is a button, not a secret.
    answer.browser_sign_in_ready = (
        not get_settings().server_mode
        and not local_mode.active()  # the browser's way in is on the closed server (D261)
        and auth.is_initialised(session)
        and (secret_box.unlocked or installation_vault.ready(session))
    )
    if is_public(request) and not answer.authenticated:
        # Whether the vault is open and how many people are signed in were this machine's own
        # business while only this machine could ask. A stranger at the public address is told
        # what the sign-in screen needs and nothing about the room behind it (**D125**).
        answer.unlocked = False
        answer.sessions = 0
    return answer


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


@router.post("/login", response_model=SessionOut)
def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The email and the password — then, with the authenticator code, the sign-in itself.

    Every refused attempt is written to ``login_events`` with the address and the device it
    came from; a wrong password counts toward the lockout and says only that the pair did not
    match. What comes back when the password is right is one of three things:

    * ``code_required`` — the request carried no code, and the code is what is next
      (**D207**). Nobody is signed in and nothing is kept between the two requests: the form
      asks for the code and sends the email, the password and the code together;
    * ``vault_required`` — everything was right and the vault is shut: ``/auth/vault`` next,
      and the pending cookie carries the sign-in until then;
    * a session.

    With ``remember`` (**D208**), on a PC, a sign-in that ends in a session is kept: the
    answer sets a second cookie, and ``/auth/resume`` is how its holder comes back.
    """
    _guard_csrf(request)
    result = auth.login(
        session,
        identifier=payload.identifier,
        password=payload.password,
        code=payload.code,
        passphrase=payload.passphrase,
        remember=payload.remember,
        kept_token=request.cookies.get(KEPT_COOKIE),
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
        kept_token=request.cookies.get(KEPT_COOKIE),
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
        _settle_kept(request, response, result.kept_token)
        answer = _state(session, request, token=result.token)
        # The first sign-in on a PC made the vault; its recovery key is in this answer and
        # in no other (D112). Shown once, as D127's is: nothing between here and the screen
        # may keep a copy.
        answer.recovery_key = result.recovery_key
        answer.recovery_key_made_at = result.recovery_key_made_at
        if result.recovery_key:
            response.headers["Cache-Control"] = "no-store"
        return answer
    if result.stage == "code":
        # The first half only (D207): no session and no cookie, and nothing waiting here for
        # the second — that request is a whole sign-in of its own.
        answer = _state(session, request)
        answer.code_required = True
        answer.password_checked = result.password_checked
        return answer
    assert result.pending_id is not None
    _set_pending(response, result.pending_id)
    return _state(session, request, pending_id=result.pending_id)


@router.post(
    "/resume",
    response_model=SessionOut,
    dependencies=[Depends(pc_only("A kept sign-in"))],
)
def resume(
    request: Request,
    payload: ResumeRequest,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """A kept sign-in comes back (**D208**): the PIN, or the password, for a session.

    For the window that ticked *Keep me signed in* and was closed since. Which sign-in is the
    cookie's to say and never the body's; the PIN is checked before anything is opened; and
    the sign-in server is asked again before anybody is let in. Five wrong tries end the
    kept sign-in, and the form is the way in after that. A PC's: the copy on a server keeps
    no sign-in and says so (``deps.pc_only``).
    """
    _guard_csrf(request)
    token = auth.resume(
        session,
        request.cookies.get(KEPT_COOKIE),
        pin=payload.pin,
        password=payload.password,
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    _set_cookie(response, token)
    return _state(session, request, token=token)


# ------------------------------------------- a desktop signs in through the browser (D210)

#: The window's own secret for one sign-in through the browser (Ruling 18). The state goes
#: through the system browser — the address, its history — so it cannot be what claims the
#: session; this cookie, which only the window is ever sent, is. Its own path, so it rides on
#: the status and claim requests and on nothing else, and the callback, which the system
#: browser makes, never sets or reads one.
DEVICE_COOKIE = "tgsell_device"
DEVICE_PATH = "/api/v1/auth/device"

_YOU_ARE_IN = "You're signed in to Saba Center. You can close this tab and go back to the app."
_NOT_SIGNED_IN = "Saba Center could not sign you in from here. Go back to the app to try again."


def _the_page_back(sentence: str) -> HTMLResponse:
    """What the system browser is left showing: one sentence, no script, nothing fetched, and
    nothing kept or passed on — the address it came from carries a code."""
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Saba Center</title></head>"
        '<body style="font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;'
        f'padding:0 1rem"><h1 style="font-size:1.25rem">Saba Center</h1><p>{sentence}</p>'
        "</body></html>"
    )
    return HTMLResponse(
        page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    )


@router.post(
    "/device/start",
    response_model=DeviceStartOut,
    dependencies=[Depends(pc_only("Signing in through the browser"))],
)
def start_device_sign_in(
    request: Request,
    payload: DeviceStartIn,
    response: Response,
    session: Session = Depends(db_session),
) -> DeviceStartOut:
    """Where to send this PC's own browser to sign in (**D210**), and the state to ask about.

    The way back is this app's own callback on ``127.0.0.1`` — the literal address, never
    ``localhost``, which a browser may resolve to ``::1`` where nothing listens. The window's
    cookie is set here, on this answer, and on no other.
    """
    _guard_csrf(request)
    secret = pysecrets.token_urlsafe(32)
    redirect_uri = (
        f"http://127.0.0.1:{request.url.port or 80}{request.app.url_path_for('device_callback')}"
    )
    try:
        started = auth.begin_device_sign_in(
            session, redirect_uri=redirect_uri, keep=payload.keep, window_secret=secret
        )
    except auth.HandOffStopped as stopped:
        raise ConflictError(
            "Browser sign-in is not available here yet.",
            code="auth.browser_sign_in_unavailable",
            details={"reason": stopped.reason},
        ) from stopped
    response.set_cookie(
        DEVICE_COOKIE,
        secret,
        httponly=True,
        samesite="strict",
        secure=_over_https(),
        path=DEVICE_PATH,
        max_age=int(auth.DEVICE_SIGN_IN_TTL.total_seconds()),
    )
    return DeviceStartOut(state=started.state, authorize_url=started.authorize_url)


@router.get(
    "/device/callback",
    name="device_callback",
    response_class=HTMLResponse,
    dependencies=[Depends(pc_only("Signing in through the browser"))],
)
def device_callback(
    request: Request,
    session: Session = Depends(db_session),
    code: _AsItCame = "",
    state: _AsItCame = "",
    error: _AsItCame = "",
) -> HTMLResponse:
    """The way back from the website, in the system browser (**D210**).

    No CSRF check: it is a navigation the website sent the browser on, and the state — spent
    once, and known only to a sign-in this PC started — is what it is held to. It sets no
    cookie and says no more than whether to close the tab: the session is the window's to
    claim. Its query is never logged.
    """
    completed = auth.finish_device_sign_in(
        session,
        state=state,
        code=code,
        error=error,
        client_ip=client_ip(request),
        user_agent=user_agent(request),
    )
    return _the_page_back(_YOU_ARE_IN if completed else _NOT_SIGNED_IN)


@router.get(
    "/device/status",
    response_model=DeviceStatusOut,
    dependencies=[Depends(pc_only("Signing in through the browser"))],
)
def device_sign_in_status(request: Request, state: _AsItCame = "") -> DeviceStatusOut:
    """How the sign-in this window started stands. A state with no cookie, or another's, is
    ``unknown`` — the same answer as one that never was."""
    standing, reason = auth.device_sign_in_status(
        state, window_secret=request.cookies.get(DEVICE_COOKIE, "")
    )
    return DeviceStatusOut(status=standing, reason=reason)


@router.post(
    "/device/claim",
    response_model=SessionOut,
    dependencies=[Depends(pc_only("Signing in through the browser"))],
)
def claim_device_sign_in(
    request: Request,
    payload: DeviceClaimIn,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """The window takes the session the browser's sign-in ended in — once.

    Held to the state **and** this window's cookie: anything else is as if nothing waited,
    and consumes nothing. The session arrives as the form's does, with a kept sign-in when
    one was asked for; for somebody with a PIN, behind the screen curtain.
    """
    _guard_csrf(request)
    claim = auth.claim_device_sign_in(
        payload.state, window_secret=request.cookies.get(DEVICE_COOKIE, "")
    )
    if claim is None:
        raise ConflictError(
            "That sign-in is not waiting here.", code="auth.browser_sign_in_not_waiting"
        )
    response.delete_cookie(DEVICE_COOKIE, path=DEVICE_PATH)
    _set_cookie(response, claim.token)
    _settle_kept(request, response, claim.kept_token)
    return _state(session, request, token=claim.token)


@router.post(
    "/device/cancel",
    status_code=204,
    dependencies=[Depends(pc_only("Signing in through the browser"))],
)
def cancel_device_sign_in(
    request: Request,
    payload: DeviceClaimIn,
    response: Response,
    session: Session = Depends(db_session),
) -> Response:
    """The window gives up on the sign-in through the browser it started (D218): it ends here,
    and a late *Allow* in the browser opens nothing. Held to the state and this window's cookie,
    as the claim is; anything else changes nothing and is answered the same."""
    _guard_csrf(request)
    auth.cancel_device_sign_in(
        session, payload.state, window_secret=request.cookies.get(DEVICE_COOKIE, "")
    )
    response.delete_cookie(DEVICE_COOKIE, path=DEVICE_PATH)
    response.status_code = 204
    return response


# ------------------------------------------------- one sign-in for both sites (D128)

#: The cookie that ties a way back to the browser that was sent away. Its own name and its own
#: path, so it rides on the two hand-off requests and on nothing else this app is ever sent.
HANDOFF_COOKIE = "tgsell_handoff"
HANDOFF_PATH = "/api/v1/auth/handoff"

#: A way back's query, taken as it comes: its shape is the service's to judge, and whatever
#: it is, the answer is the gate with a reason — never a 422 page in front of a person.
_AsItCame = Annotated[str, Query()]


def _only_on_a_server() -> None:
    """A PC answers its own machine and has no second site to share a sign-in with: there the
    hand-off is not a page that refuses, it is no page at all."""
    if not get_settings().server_mode:
        raise NotFoundError("There is no such page.")


def _nothing_kept(response: RedirectResponse) -> RedirectResponse:
    """A redirect that carries a state or ends a sign-in is for one browser, once: no cache
    keeps it, and the address it came from is not passed on to where it goes."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _forget_the_hand_off(response: RedirectResponse) -> RedirectResponse:
    response.delete_cookie(
        HANDOFF_COOKIE, path=HANDOFF_PATH, secure=True, httponly=True, samesite="lax"
    )
    return _nothing_kept(response)


def _to_the_gate(stopped: auth.HandOffStopped) -> RedirectResponse:
    """Back to this app's own front page, with the reason for the gate to put into words.

    The address is made of a constant and one of the service's own closed list of reasons —
    never of anything a caller, or the sign-in server, sent.
    """
    return _forget_the_hand_off(
        RedirectResponse(f"/?signin={stopped.reason}", status_code=status.HTTP_303_SEE_OTHER)
    )


@router.get(
    "/handoff/start",
    response_class=RedirectResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    dependencies=[Depends(_only_on_a_server)],
)
def start_hand_off() -> RedirectResponse:
    """Send this browser to the sign-in server to be vouched for (**D128**).

    For somebody already signed in at the website: it answers with a code and this app signs
    them in without asking again. Asks nobody who they are — that is the point — and gives a
    stranger nothing: a state made here, the hash of a verifier that stays here, and an address
    made of this app's own settings. Nothing in the request chooses where the browser goes.
    """
    try:
        state, url = auth.begin_handoff()
    except auth.HandOffStopped as stopped:
        return _to_the_gate(stopped)
    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    response.set_cookie(
        HANDOFF_COOKIE,
        state,
        httponly=True,
        # A server is HTTPS only; and *Lax*, not *Strict*: the way back is a navigation that
        # began on the website, which is the one journey this cookie exists for.
        secure=True,
        samesite="lax",
        path=HANDOFF_PATH,
        max_age=int(auth.HANDOFF_TTL.total_seconds()),
    )
    return _nothing_kept(response)


@router.get(
    "/handoff/callback",
    response_class=RedirectResponse,
    status_code=status.HTTP_303_SEE_OTHER,
    dependencies=[Depends(_only_on_a_server)],
)
def finish_hand_off(
    request: Request,
    session: Session = Depends(db_session),
    code: _AsItCame = "",
    state: _AsItCame = "",
    error: _AsItCame = "",
) -> RedirectResponse:
    """The way back from the sign-in server: a session, or the gate with a reason.

    Everything is `auth.finish_handoff`'s to decide — the state against this browser's cookie,
    the one exchange, and whether this installation lets the person in (found or made as the
    form finds or makes them; refused when switched off here, when there is no vault yet, and
    when the vault is shut). Whatever it comes to,
    the answer is a redirect to this app's own front page and the hand-off's cookie is taken
    back; a session's cookie is set exactly as the form sets it.
    """
    try:
        token = auth.finish_handoff(
            session,
            state=state,
            cookie=request.cookies.get(HANDOFF_COOKIE, ""),
            code=code,
            error=error,
            client_ip=client_ip(request),
            user_agent=user_agent(request),
        )
    except auth.HandOffStopped as stopped:
        return _to_the_gate(stopped)
    response = _forget_the_hand_off(RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER))
    _set_cookie(response, token)
    return response


@router.post("/logout", response_model=SessionOut)
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(db_session),
) -> SessionOut:
    """End this browser's session. The vault locks with the last session, as it always has.

    And the sign-in this window was asked to keep (**D208**): signing out means the email, the
    password and the code the next time, which is what the button says. Closing the app is
    what keeps one. *Use another account* on the welcome-back screen is this route too, with
    no session to end — only the kept sign-in.
    """
    _guard_csrf(request)
    auth.logout(session, request.cookies.get(SESSION_COOKIE))
    kept_sign_ins.forget(session, request.cookies.get(KEPT_COOKIE), reason="logout")
    # *Start over* on the gate is a logout with no session to end: what it is actually
    # throwing away is the half-finished sign-in behind the pending cookie. Deleting the
    # cookie alone left the proven-password record standing in memory for its full half
    # hour (`auth.PENDING_LOGIN_TTL`).
    auth.discard_pending_login(request.cookies.get(PENDING_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/api")
    response.delete_cookie(PENDING_COOKIE, path="/api")
    response.delete_cookie(KEPT_COOKIE, path=KEPT_PATH)
    # Built from what is left, not from the cookies this request arrived with: the kept
    # sign-in has just been ended, and the answer must not offer it back.
    answer = _state(session, request)
    answer.kept_sign_in = None
    return answer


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
    # Every kept sign-in went with the key (`auth.lock_vault`); this window's cookie names
    # nothing now.
    response.delete_cookie(KEPT_COOKIE, path=KEPT_PATH)
    return _state(session, request)


@router.post("/vault/recovery-key", response_model=RecoveryKeyOut)
def new_recovery_key(
    request: Request,
    payload: ProvePasswordRequest,
    response: Response,
    session: Session = Depends(db_session),
    _person: object = Depends(require_claimed),
    _owner: object = Depends(require_permission("safety.override")),
) -> RecoveryKeyOut:
    """Make a new recovery key, and hand it back once (**D127**).

    For a recovery key that was lost, or seen by the wrong eyes, while the vault is open. The
    vault's key is wrapped under the new one in place of the old; the old one then opens
    nothing here, and every password that opened the vault still does.

    **An owner's**, by the permission that already means *the last lock is the owner's* —
    owner-only, not grantable. **A person's**, never a program's: an API key is a string in
    somebody else's file, and this answer would be in that file's hands. **With their own
    password in the request**, the rule the PIN and the second factor have: a session found
    unattended must not be able to mint the key to everything behind it.
    """
    _guard_csrf(request)
    user = _prove_password(session, request, payload, to="make a new recovery key")
    if user is None:  # `require_claimed` has already refused a session with nobody behind it
        from ..deps import ForbiddenError

        raise ForbiddenError("A recovery key is made by a person, and this session is not one.")
    made = auth.replace_recovery_key(session, user)
    # Shown once: nothing between here and the screen may keep a copy.
    response.headers["Cache-Control"] = "no-store"
    return RecoveryKeyOut(
        recovery_key=made.key,
        backups_rewrapped=made.backups.rewrapped,
        backups_left=list(made.backups.left),
        old_row_wiped=made.old_row_wiped,
        made_at=made.made_at,
    )


@router.post("/vault/recovery-key/saved", response_model=SessionOut)
def say_the_recovery_key_is_saved(
    request: Request,
    payload: RecoveryKeySavedRequest,
    session: Session = Depends(db_session),
    _person: object = Depends(require_claimed),
    _owner: object = Depends(require_permission("safety.override")),
) -> SessionOut:
    """An owner says the vault's newest recovery key is saved (**D244**).

    The key is shown once and kept nowhere (D112, D127), so a window that closed, reloaded or
    crashed before *Continue* took it, and nothing ever said so. What the server keeps instead
    is that nobody has said it is saved; this takes that away. Sent by the first run's
    *Continue*, by *I have saved it* under a new key, and by the gate's *I saved that one
    somewhere safe* for a key the person did keep before the window closed.

    The people who may make a key (D127): an owner, a person and not a program. No password:
    this hands nothing back and opens nothing, it only stops a question. The answer is the
    session, so the gate draws its next face at once.

    Said of one key: ``made_at`` is when the key on that screen was made. A newer key made
    since — in another tab, another session, or by *Make a new recovery key* still answering —
    is not marked saved by it: 409 ``vault.recovery_key_replaced``.
    """
    _guard_csrf(request)
    user = _current_user(session, request)
    if user is None:  # `require_claimed` has already refused a session with nobody behind it
        from ..deps import ForbiddenError

        raise ForbiddenError("A recovery key is saved by a person, and this session is not one.")
    auth.recovery_key_saved(session, user, payload.made_at)
    return _state(session, request, token=request.cookies.get(SESSION_COOKIE))


# -------------------------------------------------------------- the screen lock
#
# The desktop app's, since 2026-11-19 (the owner: "in this site we don't need the screen lock,
# keep this in the desktop app"). It is a curtain for a PC a person steps away from; on the
# copy on a server, signing out is the answer, and locking and setting a PIN are refused there
# in one sentence (`deps.pc_only`). Unlocking, reading whether a PIN is set and clearing one
# still answer everywhere, so a session that was locked before the change can be opened.


@router.post(
    "/screen/lock",
    response_model=SessionOut,
    dependencies=[Depends(pc_only("The screen lock"))],
)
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
    the token in the cookie is what it acts on. Five wrong tries of either kind end it, and
    the sign-in this window was asked to keep.
    """
    _guard_csrf(request)
    auth.unlock_screen(
        session,
        request.cookies.get(SESSION_COOKIE),
        pin=payload.pin,
        password=payload.password,
        kept_token=request.cookies.get(KEPT_COOKIE),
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


@router.put(
    "/screen/pin",
    response_model=ScreenLockOut,
    dependencies=[Depends(pc_only("The screen lock"))],
)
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
    """Sign out everywhere else. This browser keeps its session — and its own kept sign-in,
    if it has one; every other window's is ended with its session (**D208**)."""
    principal = request.state.principal
    if principal.user_id is None:
        return RevokedOut(revoked=0)
    count = auth.end_everywhere(
        session,
        principal.user_id,
        except_token=principal.token,
        except_kept=request.cookies.get(KEPT_COOKIE),
    )
    auth.flush_closures(session)
    return RevokedOut(revoked=count)


# Kept importable by name for the vault-lock permission gate on the rail.
_ = require_permission
