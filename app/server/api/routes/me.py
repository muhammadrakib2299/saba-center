"""My account: the signed-in person's own profile, password, picture and sign-in activity.

On the desktop app the details and the picture are read-only (2026-11-25, the owner: "keep
edit, update, all those actions in center.sabamobela.com"): their changes are refused on a PC
(`deps.site_only`) and made on the copy on the server.

Everything here is scoped to *the person asking*, by construction — there is no id in the
path to get wrong. What they may see of anyone else lives under ``/users`` behind a
permission; what they may see of themselves is all of it.

A passphrase-only (legacy) session has no row to show and gets a 409 that says so.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...domain.errors import ConflictError, NotFoundError
from ...infra.models import User
from ...services import auth, login_history
from ...services import users as users_service
from ...services.auth import Principal
from ..deps import db_session, require_principal, site_only
from ..schemas import (
    LoginActivityOut,
    LoginEventOut,
    LoginStatsOut,
    ProfilePatchRequest,
    SessionInfoOut,
    UserOut,
)

router = APIRouter(prefix="/me", tags=["people"])


def _me(session: Session, principal: Principal) -> User:
    if principal.user_id is None:
        raise ConflictError(
            "This is a vault-key-only session with no account behind it. Claim the "
            "installation to create one."
        )
    user = session.get(User, principal.user_id)
    if user is None or user.deleted_at is not None:
        raise NotFoundError("Your account no longer exists.")
    return user


def _out(session: Session, user: User) -> UserOut:
    return UserOut(**users_service.summarise(session, user))


@router.get("", response_model=UserOut)
def profile(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> UserOut:
    return _out(session, _me(session, principal))


@router.patch(
    "",
    response_model=UserOut,
    # Read-only on the desktop app (2026-11-25): the details are changed at center.sabamobela.com.
    # Who is asking comes first, so a key is refused at the door as on every person's route.
    dependencies=[
        Depends(require_principal),
        Depends(site_only("Your name, username, email or phone")),
    ],
)
def update_profile(
    payload: ProfilePatchRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> UserOut:
    """Name, username, email, phone. Role and standing are not yours to change here."""
    user = _me(session, principal)
    users_service.update_profile(
        session,
        user,
        username=payload.username,
        email=payload.email,
        phone=payload.phone,
        full_name=payload.full_name,
        actor=principal.username,
    )
    session.flush()
    return _out(session, user)


@router.get("/avatar")
def my_avatar(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> FileResponse:
    user = _me(session, principal)
    media = users_service.avatar_media_type(user.id)
    if user.avatar_at is None or media is None:
        raise NotFoundError("You have no profile picture yet.")
    return FileResponse(
        users_service.avatar_path(user.id),
        media_type=media,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.put(
    "/avatar",
    response_model=UserOut,
    dependencies=[Depends(require_principal), Depends(site_only("Your profile picture"))],
)
async def set_avatar(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> UserOut:
    """A PNG or JPEG under 1 MB. Checked by its bytes, not its name."""
    user = _me(session, principal)
    data = await file.read(users_service.AVATAR_MAX_BYTES + 1)
    users_service.set_avatar(session, user, data, actor=principal.username)
    return _out(session, user)


@router.delete(
    "/avatar",
    response_model=UserOut,
    dependencies=[Depends(require_principal), Depends(site_only("Your profile picture"))],
)
def remove_avatar(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> UserOut:
    user = _me(session, principal)
    users_service.remove_avatar(session, user, actor=principal.username)
    return _out(session, user)


@router.get("/login-activity", response_model=LoginActivityOut)
def login_activity(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> LoginActivityOut:
    """Your own figures, your last twenty attempts, and every session you hold right now."""
    user = _me(session, principal)
    rows, _total = login_history.list_events(session, user_id=user.id, page=1, page_size=20)
    return LoginActivityOut(
        stats=LoginStatsOut(**login_history.stats_for(session, user)),
        recent=[LoginEventOut(**login_history.summarise(row)) for row in rows],
        sessions=[
            SessionInfoOut(**row)
            for row in auth.sessions_for(user.id, current_token=principal.token)
        ],
    )
