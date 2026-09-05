"""Teams: named groups of people. Grouping, not permission — a grant belongs to a person."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...services import users as users_service
from ...services.auth import Principal
from ..deps import db_session, require_permission
from ..schemas import TeamCreateRequest, TeamMemberRequest, TeamOut, TeamPatchRequest

router = APIRouter(prefix="/teams", tags=["people"])


def _out(session: Session, team) -> TeamOut:
    return TeamOut(**users_service.summarise_team(session, team))


@router.get("", response_model=list[TeamOut])
def list_teams(
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("users.read")),
) -> list[TeamOut]:
    return [_out(session, team) for team in users_service.list_teams(session)]


@router.post("", response_model=TeamOut, status_code=201)
def create_team(
    payload: TeamCreateRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TeamOut:
    team = users_service.create_team(
        session,
        name=payload.name,
        description=payload.description,
        created_by=principal.user_id,
        actor=principal.username,
    )
    return _out(session, team)


@router.get("/{team_id}", response_model=TeamOut)
def get_team(
    team_id: int,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("users.read")),
) -> TeamOut:
    return _out(session, users_service.get_team(session, team_id))


@router.patch("/{team_id}", response_model=TeamOut)
def patch_team(
    team_id: int,
    payload: TeamPatchRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TeamOut:
    team = users_service.get_team(session, team_id)
    users_service.update_team(
        session,
        team,
        name=payload.name,
        description=payload.description,
        actor=principal.username,
    )
    return _out(session, team)


@router.delete("/{team_id}", response_model=TeamOut)
def delete_team(
    team_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TeamOut:
    team = users_service.get_team(session, team_id)
    users_service.delete_team(session, team, actor=principal.username)
    return _out(session, team)


@router.post("/{team_id}/members", response_model=TeamOut)
def add_member(
    team_id: int,
    payload: TeamMemberRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TeamOut:
    team = users_service.get_team(session, team_id)
    user = users_service.get_user(session, payload.user_id)
    users_service.add_member(
        session, team, user, added_by=principal.user_id, actor=principal.username
    )
    return _out(session, team)


@router.delete("/{team_id}/members/{user_id}", response_model=TeamOut)
def remove_member(
    team_id: int,
    user_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("users.manage")),
) -> TeamOut:
    team = users_service.get_team(session, team_id)
    user = users_service.get_user(session, user_id)
    users_service.remove_member(session, team, user, actor=principal.username)
    return _out(session, team)
