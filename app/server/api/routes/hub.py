"""The hub's pages on center (H-16, **D220**): *Overview*, *Installations*, *Event log*.

Read from the hub's staff process for the person signed in here, who must hold ``hub.read``.
center.sabamobela.com's alone: on a PC these routes answer that the hub's pages are the site's
(the desktop app reads nothing of the fleet, D219), and the pages are not offered there.

Nothing here writes. *Revoke* stays on the website's Admin Portal, which owns installations
(HB-14); the kill switch is H-33's.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from ...config import get_settings
from ...infra import hub_staff
from ...services.auth import Principal
from ..deps import require_permission

router = APIRouter(prefix="/hub", tags=["hub"])


def _the_sites_only() -> None:
    if not get_settings().server_mode:
        raise hub_staff.HubNotConnected(
            "The hub's pages are center.sabamobela.com's, not the desktop app's."
        )


def _person(principal: Principal) -> str:
    """Who the hub records as asking: this copy's own id for the person, never their address."""
    return f"user:{principal.user_id}" if principal.user_id is not None else "user:session"


@router.get("/status", dependencies=[Depends(_the_sites_only)])
def hub_status(_: Principal = Depends(require_permission("hub.read"))) -> dict[str, Any]:
    """Whether this site can read the hub: the pages ask first, and say so when it cannot."""
    return {"connected": hub_staff.connected()}


@router.get("/overview", dependencies=[Depends(_the_sites_only)])
def hub_overview(principal: Principal = Depends(require_permission("hub.read"))) -> dict[str, Any]:
    return hub_staff.read("overview", person=_person(principal))


@router.get("/installations", dependencies=[Depends(_the_sites_only)])
def hub_installations(
    kind: str | None = Query(default=None, pattern="^(client|team)$"),
    state: str | None = Query(default=None, pattern="^(active|revoked|online)$"),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    principal: Principal = Depends(require_permission("hub.read")),
) -> dict[str, Any]:
    return hub_staff.read(
        "installations",
        person=_person(principal),
        params={"kind": kind, "state": state, "q": q, "limit": limit, "offset": offset},
    )


@router.get("/events", dependencies=[Depends(_the_sites_only)])
def hub_events(
    type: str | None = Query(default=None, max_length=64),
    installation: str | None = Query(default=None, max_length=64),
    tenant: str | None = Query(default=None, max_length=36),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission("hub.read")),
) -> dict[str, Any]:
    return hub_staff.read(
        "events",
        person=_person(principal),
        params={
            "type": type,
            "installation": installation,
            "tenant": tenant,
            "before": before,
            "limit": limit,
        },
    )


@router.get("/events/verify", dependencies=[Depends(_the_sites_only)])
def hub_verify(principal: Principal = Depends(require_permission("hub.read"))) -> dict[str, Any]:
    return hub_staff.read("events/verify", person=_person(principal))
