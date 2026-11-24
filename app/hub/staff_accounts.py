"""The accounts at the hub, as staff see and assign them (H-30, H-34; the spec's 6.8).

Read by center's *Hub* pages through `hub-staff` with an assertion per read (D220):

* ``GET /staff/accounts`` -- the inventory, filtered by state, client, holder and country: each
  account's client, country, the last digits of its number, its state and why if in review,
  whom it is assigned to and its live lease. Never a file, a key or a whole number.
* ``GET /staff/leases`` -- who holds what, live ones first by expiry, or the ended ones.
* ``POST /staff/assignments`` and ``POST /staff/assignments/release`` -- accounts given to, or
  taken back from, a team computer; ``POST /staff/review/{account}`` -- an account in review
  settled. Each change needs ``hub.assign`` in the assertion (center's *Assign accounts*).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text

from app.hub.db import as_staff
from app.hub.leases import MOST_AT_ONCE, assign, settle_review, unassign
from app.hub.staff import (
    PAGE_MAX,
    STAFF_PREFIX,
    StaffCaller,
    StaffForbidden,
    StaffInvalid,
    _read,
    _state,
    require_staff,
)

_NO_STORE = {"Cache-Control": "no-store"}
ACCOUNT_STATES = ("available", "quarantined", "leased", "review", "done", "gone")
LEASE_STATES = ("active", "released", "completed", "expired", "revoked")

router = APIRouter(prefix=STAFF_PREFIX)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


class AssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[uuid.UUID] = Field(min_length=1, max_length=MOST_AT_ONCE)
    installation_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[uuid.UUID] = Field(min_length=1, max_length=MOST_AT_ONCE)


class SettleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: str = Field(pattern="^(available|gone)$")


async def _body(request: Request, model: type[BaseModel]) -> Any:
    try:
        return model.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise StaffInvalid() from None


def _may_assign(caller: StaffCaller) -> None:
    if "hub.assign" not in caller.may:
        raise StaffForbidden()


@router.get("/accounts")
def accounts(
    request: Request,
    response: Response,
    state: str | None = Query(default=None),
    tenant: uuid.UUID | None = Query(default=None),
    installation: str | None = Query(default=None, max_length=64),
    country: str | None = Query(default=None, pattern="^[A-Z]{2}$"),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """The inventory, newest first, with the counts by state for the whole of it."""
    if state is not None and state not in ACCOUNT_STATES:
        raise StaffInvalid()
    where, params = ["true"], {"limit": limit, "offset": offset}
    if state is not None:
        where.append("a.state = :state")
        params["state"] = state
    if tenant is not None:
        where.append("a.tenant_id = :tenant")
        params["tenant"] = tenant
    if installation is not None:
        where.append("a.assigned_installation = :installation")
        params["installation"] = installation
    if country is not None:
        where.append("a.country = :country")
        params["country"] = country
    clause = " and ".join(where)
    with _read(request) as db:
        as_staff(db)
        total = db.execute(
            text(f"select count(*) from accounts a where {clause}"), params
        ).scalar_one()
        by_state = dict(
            db.execute(text("select state, count(*) from accounts group by state")).all()
        )
        rows = db.execute(
            text(
                "select a.account_id, a.tenant_id, a.country, a.phone_tail, a.state, "
                "a.review_reason, a.assigned_installation, a.assigned_at, a.assigned_by, "
                "a.created_at, a.batch_id, l.lease_id, l.fencing, l.installation_id as holder, "
                "l.expires_at "
                "from accounts a left join leases l "
                "on l.account_id = a.account_id and l.state = 'active' "
                f"where {clause} order by a.created_at desc, a.account_id "
                "limit :limit offset :offset"
            ),
            params,
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "total": int(total),
        "by_state": {name: int(by_state.get(name, 0)) for name in ACCOUNT_STATES},
        "items": [
            {
                "account_id": str(row.account_id),
                "tenant_id": str(row.tenant_id),
                "country": row.country,
                "phone_tail": row.phone_tail,
                "state": row.state,
                "review_reason": row.review_reason,
                "assigned_installation": row.assigned_installation,
                "assigned_at": _iso(row.assigned_at),
                "assigned_by": row.assigned_by,
                "created_at": _iso(row.created_at),
                "batch_id": str(row.batch_id),
                "lease": None
                if row.lease_id is None
                else {
                    "lease_id": str(row.lease_id),
                    "fencing": int(row.fencing),
                    "installation_id": row.holder,
                    "expires_at": _iso(row.expires_at),
                },
            }
            for row in rows
        ],
    }


@router.get("/leases")
def leases(
    request: Request,
    response: Response,
    state: str = Query(default="active"),
    installation: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """Who holds what: the live leases by expiry (soonest first), or the ended ones, newest
    first; with how many are live and how many accounts wait in review."""
    if state not in LEASE_STATES:
        raise StaffInvalid()
    params: dict[str, Any] = {"state": state, "limit": limit}
    holder = ""
    if installation is not None:
        holder = " and l.installation_id = :installation"
        params["installation"] = installation
    order = "l.expires_at asc" if state == "active" else "l.ended_at desc"
    with _read(request) as db:
        as_staff(db)
        live = db.execute(text("select count(*) from leases where state = 'active'")).scalar_one()
        review = db.execute(
            text("select count(*) from accounts where state = 'review'")
        ).scalar_one()
        rows = db.execute(
            text(
                "select l.lease_id, l.account_id, l.tenant_id, l.installation_id, l.member_id, "
                "l.fencing, l.state, l.granted_at, l.expires_at, l.renewed_at, l.ended_at, "
                "l.end_reason, l.outcome, a.country, a.phone_tail "
                "from leases l join accounts a on a.account_id = l.account_id "
                f"where l.state = :state{holder} order by {order} limit :limit"
            ),
            params,
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "live": int(live),
        "in_review": int(review),
        "items": [
            {
                "lease_id": str(row.lease_id),
                "account_id": str(row.account_id),
                "tenant_id": str(row.tenant_id),
                "installation_id": row.installation_id,
                "member_id": str(row.member_id),
                "fencing": int(row.fencing),
                "state": row.state,
                "granted_at": _iso(row.granted_at),
                "expires_at": _iso(row.expires_at),
                "renewed_at": _iso(row.renewed_at),
                "ended_at": _iso(row.ended_at),
                "end_reason": row.end_reason,
                "outcome": row.outcome,
                "country": row.country,
                "phone_tail": row.phone_tail,
            }
            for row in rows
        ],
    }


def _change(request: Request, work: Any) -> Any:
    state = _state(request)
    assert state.database is not None

    def run() -> Any:
        with state.database.session() as db:  # type: ignore[union-attr]
            answer = work(db)
            db.commit()
            return answer

    return asyncio.to_thread(run)


@router.post("/assignments")
async def post_assignments(
    request: Request, response: Response, caller: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    """Accounts given to a team computer: those that are free; the rest are counted, skipped."""
    _may_assign(caller)
    body: AssignIn = await _body(request, AssignIn)
    answer = await _change(
        request,
        lambda db: assign(db, list(body.account_ids), body.installation_id, caller.person[:64]),
    )
    response.headers.update(_NO_STORE)
    return answer


@router.post("/assignments/release")
async def post_assignments_release(
    request: Request, response: Response, caller: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    """Assignments taken back, except where a lease is live."""
    _may_assign(caller)
    body: ReleaseIn = await _body(request, ReleaseIn)
    answer = await _change(request, lambda db: unassign(db, list(body.account_ids)))
    response.headers.update(_NO_STORE)
    return answer


@router.post("/review/{account_id}")
async def post_review(
    account_id: uuid.UUID,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """An account in review, settled: back to *available*, or *gone*."""
    _may_assign(caller)
    body: SettleIn = await _body(request, SettleIn)
    answer = await _change(request, lambda db: settle_review(db, account_id, body.to))
    response.headers.update(_NO_STORE)
    return answer


__all__ = ["router"]
