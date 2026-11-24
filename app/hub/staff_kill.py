"""The kill switch, as staff throw it from center (H-33; the spec's 6.7).

* ``GET /staff/stop`` -- whether every computer is stopped, by whom, when and why;
* ``POST /staff/stop/installations`` -- named computers stopped for good at the hub;
* ``POST /staff/stop/tenant/{tenant}`` -- every computer of one client stopped;
* ``PUT /staff/stop/fleet`` -- every computer stopped, or started again.

Each change needs ``hub.stop`` in center's assertion and a reason; each is an alert, already
seen, by whom.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.hub.kill import fleet, set_fleet, stop_installations, stop_tenant
from app.hub.staff import (
    STAFF_PREFIX,
    StaffCaller,
    StaffForbidden,
    StaffInvalid,
    _read,
    _state,
    require_staff,
)

_NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter(prefix=STAFF_PREFIX)


class StopInstallationsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    installation_ids: list[str] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=300)


class StopIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=300)


class FleetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool
    reason: str = Field(min_length=3, max_length=300)


async def _body(request: Request, model: type[BaseModel]) -> Any:
    try:
        return model.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise StaffInvalid() from None


def _may_stop(caller: StaffCaller) -> None:
    if "hub.stop" not in caller.may:
        raise StaffForbidden()


async def _change(request: Request, work: Any) -> Any:
    state = _state(request)
    assert state.database is not None

    def run() -> Any:
        with state.database.session() as db:  # type: ignore[union-attr]
            answer = work(db)
            db.commit()
            return answer

    return await asyncio.to_thread(run)


@router.get("/stop")
def get_stop(
    request: Request, response: Response, _: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    with _read(request) as db:
        answer = fleet(db)
        db.rollback()
    response.headers.update(_NO_STORE)
    return answer


@router.post("/stop/installations")
async def post_stop_installations(
    request: Request, response: Response, caller: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    _may_stop(caller)
    body: StopInstallationsIn = await _body(request, StopInstallationsIn)
    stopped = await _change(
        request,
        lambda db: stop_installations(
            db, body.installation_ids, by=caller.person, reason=body.reason
        ),
    )
    response.headers.update(_NO_STORE)
    return {"stopped": stopped}


@router.post("/stop/tenant/{tenant}")
async def post_stop_tenant(
    tenant: uuid.UUID,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    _may_stop(caller)
    body: StopIn = await _body(request, StopIn)
    stopped = await _change(
        request, lambda db: stop_tenant(db, tenant, by=caller.person, reason=body.reason)
    )
    response.headers.update(_NO_STORE)
    return {"stopped": stopped}


@router.put("/stop/fleet")
async def put_fleet(
    request: Request, response: Response, caller: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    _may_stop(caller)
    body: FleetIn = await _body(request, FleetIn)
    answer = await _change(
        request, lambda db: set_fleet(db, body.on, by=caller.person, reason=body.reason)
    )
    response.headers.update(_NO_STORE)
    return answer


__all__ = ["router"]
