"""People: the Users page, and the sign-in history an owner reads.

Every guard is on the server, in ``services/users``: who may edit whom, which role may be
handed out by whom, and that the last owner stays. The routes translate a request into a
call and a call into a response; they decide nothing themselves.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...domain.errors import NotFoundError, ValidationError
from ...domain.states import UserRole
from ...services import auth, login_history, permissions
from ...services import users as users_service
from ...services.auth import Principal
from ..deps import db_session, require_claimed, require_permission, require_principal
from ..schemas import (
    LoginEventOut,
    LoginOverviewOut,
    LoginStatsOut,
    Page,
    PermissionOut,
    TemporaryPasswordOut,
    UserCreateRequest,
    UserOut,
    UserPatchRequest,
)

router = APIRouter(tags=["people"])


def _out(session: Session, user) -> UserOut:
    return UserOut(**users_service.summarise(session, user))


def _at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError("Give the date as ISO-8601, like 2026-09-05T00:00:00Z.") from None


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(_: Principal = Depends(require_principal)) -> list[PermissionOut]:
    """Every permission this application knows, with the roles that carry it."""
    return [PermissionOut(**row) for row in permissions.describe()]


@router.get("/users", response_model=Page[UserOut])
def list_users(
    q: str | None = None,
    role: str | None = None,
    status: str | None = None,
    team: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("users.read")),
) -> Page[UserOut]:
    if role is not None and role not in {r.value for r in UserRole}:
        raise ValidationError("role must be owner, admin or member.")
    if status is not None and status not in {"active", "inactive"}:
        raise ValidationError("status must be active or inactive.")
    rows, total = users_service.list_users(
        session, q=q, role=role, status=status, team=team, page=page, page_size=page_size
    )
    return Page[UserOut](
        items=[_out(session, user) for user in rows],
        page=max(1, page),
        page_size=max(1, min(page_size, 200)),
        total=total,
    )


@router.post(
    "/users",
    response_model=UserOut,
    status_code=201,
    dependencies=[Depends(require_claimed)],
)
def create_user(
    payload: UserCreateRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> UserOut:
    """Create a person. The password you type for them is temporary by default: they are
    asked to choose their own the first time they sign in."""
    try:
        role = UserRole(payload.role)
    except ValueError:
        raise ValidationError("role must be owner, admin or member.") from None
    users_service.assert_can_assign_role(principal, role)
    if payload.extra_permissions and not principal.allows("permissions.manage"):
        raise users_service.ForbiddenError("Only an owner can grant permissions.")
    user = users_service.create_user(
        session,
        username=payload.username,
        email=payload.email,
        password=payload.password,
        phone=payload.phone,
        full_name=payload.full_name,
        team=payload.team,
        role=role,
        extra_permissions=payload.extra_permissions,
        created_by=principal.user_id,
        must_change_password=payload.must_change_password,
        actor=principal.username,
    )
    session.flush()
    return _out(session, user)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(
    user_id: int,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("users.read")),
) -> UserOut:
    return _out(session, users_service.get_user(session, user_id))


@router.patch("/users/{user_id}", response_model=UserOut, dependencies=[Depends(require_claimed)])
def patch_user(
    user_id: int,
    payload: UserPatchRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> UserOut:
    """Profile fields, role, grants and standing — each guarded on its own."""
    user = users_service.get_user(session, user_id)
    users_service.assert_can_manage(principal, user, action="edit")
    users_service.update_profile(
        session,
        user,
        username=payload.username,
        email=payload.email,
        phone=payload.phone,
        full_name=payload.full_name,
        team=payload.team,
        actor=principal.username,
    )
    if payload.role is not None:
        try:
            role = UserRole(payload.role)
        except ValueError:
            raise ValidationError("role must be owner, admin or member.") from None
        if role != UserRole(user.role):
            users_service.assert_can_assign_role(principal, role)
            users_service.set_role(session, user, role, actor=principal.username)
    if payload.extra_permissions is not None:
        if not principal.allows("permissions.manage"):
            raise users_service.ForbiddenError("Only an owner can change permissions.")
        users_service.set_grants(session, user, payload.extra_permissions, actor=principal.username)
    if payload.active is not None and payload.active != bool(user.active):
        users_service.set_active(session, user, payload.active, actor=principal.username)
        if not payload.active:
            auth.revoke_sessions(user.id, reason="revoked")
    session.flush()
    return _out(session, user)


@router.post(
    "/users/{user_id}/activate", response_model=UserOut, dependencies=[Depends(require_claimed)]
)
def activate_user(
    user_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> UserOut:
    user = users_service.get_user(session, user_id)
    users_service.assert_can_manage(principal, user, action="activate")
    users_service.set_active(session, user, True, actor=principal.username)
    return _out(session, user)


@router.post(
    "/users/{user_id}/deactivate",
    response_model=UserOut,
    dependencies=[Depends(require_claimed)],
)
def deactivate_user(
    user_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> UserOut:
    """Their sessions end now, not at their next sign-in."""
    user = users_service.get_user(session, user_id)
    users_service.assert_can_manage(principal, user, action="deactivate")
    users_service.set_active(session, user, False, actor=principal.username)
    auth.revoke_sessions(user.id, reason="revoked")
    auth.flush_closures(session)
    return _out(session, user)


@router.delete("/users/{user_id}", response_model=UserOut, dependencies=[Depends(require_claimed)])
def delete_user(
    user_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> UserOut:
    """Soft: the row stays, because history names it. The name and address are freed."""
    user = users_service.get_user(session, user_id)
    users_service.assert_can_manage(principal, user, action="delete")
    users_service.soft_delete(session, user, actor=principal.username)
    auth.revoke_sessions(user.id, reason="revoked")
    auth.flush_closures(session)
    return _out(session, user)


@router.post(
    "/users/{user_id}/reset-password",
    response_model=TemporaryPasswordOut,
    dependencies=[Depends(require_claimed)],
)
def reset_password(
    user_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TemporaryPasswordOut:
    """A temporary password, shown once. Their sessions end, and they must choose a new one.

    There is no email transport on a loopback desktop tool, so this is the reset: an owner
    or admin hands the temporary password to the person. Audited without the value.
    """
    user = users_service.get_user(session, user_id)
    users_service.assert_can_manage(principal, user, action="reset the password of")
    temporary = users_service.reset_password(session, user, actor=principal.username)
    auth.revoke_sessions(user.id, reason="password_changed")
    auth.flush_closures(session)
    return TemporaryPasswordOut(
        user_id=user.id, username=user.username, temporary_password=temporary
    )


@router.get("/users/{user_id}/avatar")
def user_avatar(
    user_id: int,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_principal),
) -> FileResponse:
    """The person's picture. Anyone signed in may see a colleague's face; 404 means initials."""
    user = users_service.get_user(session, user_id)
    media = users_service.avatar_media_type(user.id)
    if user.avatar_at is None or media is None:
        raise NotFoundError(f"{user.username} has no profile picture.")
    return FileResponse(
        users_service.avatar_path(user.id),
        media_type=media,
        headers={"Cache-Control": "private, max-age=3600"},
    )


# ------------------------------------------------------------ sign-in history


@router.get("/users/{user_id}/login-history", response_model=Page[LoginEventOut])
def user_login_history(
    user_id: int,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("audit.read")),
) -> Page[LoginEventOut]:
    user = users_service.get_user(session, user_id)
    rows, total = login_history.list_events(
        session, user_id=user.id, status=status, page=page, page_size=page_size
    )
    return Page[LoginEventOut](
        items=[LoginEventOut(**login_history.summarise(row)) for row in rows],
        page=max(1, page),
        page_size=max(1, min(page_size, 200)),
        total=total,
    )


@router.get("/users/{user_id}/login-stats", response_model=LoginStatsOut)
def user_login_stats(
    user_id: int,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("audit.read")),
) -> LoginStatsOut:
    user = users_service.get_user(session, user_id)
    return LoginStatsOut(**login_history.stats_for(session, user))


@router.get("/login-history", response_model=Page[LoginEventOut])
def all_login_history(
    request: Request,
    user_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    from_: str | None = None,
    to: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("audit.read")),
) -> Page[LoginEventOut]:
    """Every attempt by everyone, newest first. `?status=failed` is the one worth a look."""
    rows, total = login_history.list_events(
        session,
        user_id=user_id,
        status=status,
        q=q,
        from_at=_at(from_),
        to_at=_at(to),
        page=page,
        page_size=page_size,
    )
    return Page[LoginEventOut](
        items=[LoginEventOut(**login_history.summarise(row)) for row in rows],
        page=max(1, page),
        page_size=max(1, min(page_size, 200)),
        total=total,
    )


@router.get("/login-history/stats", response_model=LoginOverviewOut)
def login_overview(
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("audit.read")),
) -> LoginOverviewOut:
    return LoginOverviewOut(**login_history.overview(session))
