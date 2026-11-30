"""The team's program and its leases, over HTTP (H-30; the WebSocket's heartbeat renews too).

``GET /hub/v1/assignments`` -- what is assigned to this computer, each with its live lease;
``POST /hub/v1/leases`` -- a lease on one of them; ``POST /hub/v1/leases/renew`` -- new expiries,
and which leases were lost; ``POST /hub/v1/leases/{lease}/release`` and ``.../complete`` -- the
end of the work, with the lease's fencing number. A team token with ``hub:assignments`` only; a
client's program is refused even if its token named the scope.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.hub.auth.tokens import ProgramClaims
from app.hub.leases import (
    MOST_AT_ONCE,
    LeaseRefused,
    assignments_of,
    complete,
    grant,
    release,
    renew,
)

_NO_STORE = {"Cache-Control": "no-store"}


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: uuid.UUID


class RenewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_ids: list[uuid.UUID] = Field(max_length=MOST_AT_ONCE)


class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fencing: int = Field(ge=1)
    #: Why the computer could not take the delivery into stock: the account goes to review.
    review: str | None = Field(default=None, min_length=1, max_length=200)


class DeliveryKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    public_key: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]{43}$")


class CompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fencing: int = Field(ge=1)
    outcome: str = Field(pattern="^(done|gone)$")


class OfferMarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: str = Field(min_length=6, max_length=32)
    buyer_peer: int = Field(ge=1)
    buyer_key: str = Field(default="", max_length=64)
    buyer_name: str = Field(default="", max_length=128)
    outcome: str = Field(pattern="^(offered|refused|duplicate|sold)$")
    at: str | None = Field(default=None, max_length=64)


class RecordOffersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferMarkIn] = Field(max_length=500)


class LookupOffersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phones: list[str] = Field(max_length=1000)


def router_for(require_scope: Any) -> APIRouter:
    router = APIRouter(prefix="/hub/v1")
    may = require_scope("hub:assignments")

    def database(request: Request) -> Any:
        from app.hub.main import NoDatabase

        found = request.app.state.hub.database
        if found is None:
            raise NoDatabase()
        return found

    @router.get("/assignments")
    def get_assignments(
        request: Request,
        response: Response,
        batch: uuid.UUID | None = None,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        """What is assigned to this computer and still to be worked, each with its live lease
        if it has one. With ``batch``: this computer's accounts of that batch, in any state."""
        with database(request).session() as db:
            items = assignments_of(db, caller, batch_id=batch)
            db.rollback()
        response.headers.update(_NO_STORE)
        return {"items": items}

    @router.post("/leases", status_code=201)
    def post_lease(
        body: GrantIn, request: Request, response: Response, caller: ProgramClaims = Depends(may)
    ) -> dict[str, Any]:
        with database(request).session() as db:
            try:
                lease, new = grant(db, caller, body.account_id)
            except LeaseRefused as refused:
                if refused.code == "IN_REVIEW":
                    db.commit()  # the lease that ran out is ended, and its account in review
                raise
            db.commit()
        response.status_code = 201 if new else 200
        response.headers.update(_NO_STORE)
        return lease

    @router.post("/leases/renew")
    def post_renew(
        body: RenewIn, request: Request, response: Response, caller: ProgramClaims = Depends(may)
    ) -> dict[str, Any]:
        with database(request).session() as db:
            answer = renew(db, caller, list(body.lease_ids))
            db.commit()
        response.headers.update(_NO_STORE)
        return answer

    def _ended(request: Request, answer: dict[str, Any]) -> dict[str, Any]:
        if not answer["applied"]:
            raise LeaseRefused(
                409,
                "LEASE_ENDED",
                "This lease has ended: stop working the account. Nothing was applied; it is in "
                "review.",
                lease=answer["lease"],
            )
        return answer["lease"]

    @router.post("/leases/{lease_id}/release")
    def post_release(
        lease_id: uuid.UUID,
        body: ReleaseIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        with database(request).session() as db:
            answer = release(db, caller, lease_id, body.fencing, review=body.review)
            db.commit()
        response.headers.update(_NO_STORE)
        return _ended(request, answer)

    @router.post("/leases/{lease_id}/complete")
    def post_complete(
        lease_id: uuid.UUID,
        body: CompleteIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        with database(request).session() as db:
            answer = complete(db, caller, lease_id, body.fencing, body.outcome)
            db.commit()
        response.headers.update(_NO_STORE)
        return _ended(request, answer)

    @router.put("/installations/me/delivery-key")
    def put_delivery_key(
        body: DeliveryKeyIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        """The key this computer receives files under (H-31): the public half of an X25519 key
        it made. A new one has every live lease's key sealed again, to it."""
        from app.hub.delivery import set_delivery_key

        with database(request).session() as db:
            answer = set_delivery_key(db, caller, body.public_key)
            db.commit()
        response.headers.update(_NO_STORE)
        return answer

    @router.get("/leases/{lease_id}/file")
    def get_lease_file(
        lease_id: uuid.UUID,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        """The leased account's file as the hub keeps it, and its key sealed to this computer
        (H-31): for the holder of a live lease alone."""
        from app.hub.delivery import file_for
        from app.hub.main import NoDatabase

        files = request.app.state.hub.settings.files_dir
        if files is None:
            raise NoDatabase()
        with database(request).session() as db:
            answer = file_for(db, caller, lease_id, files)
            db.rollback()
        response.headers.update(_NO_STORE)
        return answer

    def _offer_key(request: Request) -> bytes:
        from app.hub.sealing import derive_offer_key

        settings = request.app.state.hub.settings
        key = derive_offer_key(settings.signing_key, settings.offer_key)
        if key is None:
            raise LeaseRefused(
                503,
                "OFFERS_UNAVAILABLE",
                "This hub has no signing or offer key configured for cross-computer offer marks.",
            )
        return key

    @router.post("/offers")
    def post_offers(
        body: RecordOffersIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        """Record offers made by this team computer so other computers avoid duplicates (todo §29)."""
        from app.hub.offers import record_offers

        key = _offer_key(request)
        with database(request).session() as db:
            answer = record_offers(db, caller, [item.model_dump() for item in body.offers], key=key)
            db.commit()
        response.headers.update(_NO_STORE)
        return answer

    @router.post("/offers/lookup")
    def post_offers_lookup(
        body: LookupOffersIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may),
    ) -> dict[str, Any]:
        """Ask which buyers any team computer has already offered or sold these numbers to."""
        from app.hub.offers import lookup_offers

        key = _offer_key(request)
        with database(request).session() as db:
            answer = lookup_offers(db, caller, list(body.phones), key=key)
            db.rollback()
        response.headers.update(_NO_STORE)
        return answer

    return router


__all__ = ["router_for"]
