"""The hub's application (H-10): its health, and the door every program comes through.

`create_app` builds it; `python -m app.hub` serves it. No interactive API documents are served:
the hub's callers are its own programs, and a public map of its routes helps nobody else.

Every route a program calls depends on `require_installation`, which takes the request's
`Authorization: DPoP <token>` and `DPoP: <proof>` headers and returns the checked claims, or
answers 401 with `WWW-Authenticate: DPoP` and nothing about which check failed (RFC 9449 §7.1).
A token sent as `Bearer` is refused: every program token is bound to its installation's key.
With a database, each request that passes is a contact (H-12): the installation is recorded or
kept up to date -- with the version the program says in `Saba-Client-Version` -- and refused
once revoked.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

import structlog
from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response, WebSocket
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.hub.auth.dpop import MemoryReplayStore, ReplayStore, verify_proof
from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys, fetch_from
from app.hub.auth.tokens import ProgramClaims, verify_access_token
from app.hub.config import HubSettings, get_hub_settings
from app.hub.connect import ConnectionRegistry, handle_connect
from app.hub.db import HubDatabase, PostgresReplayStore
from app.hub.events import MAX_BATCH, Incoming, append_batch
from app.hub.installations import record_contact, reported_version
from app.hub.intake import IntakeRefused, IntakeStore
from app.hub.intake import router_for as intake_router_for
from app.hub.kill import FleetStopped, fleet_stopped
from app.hub.lease_routes import router_for as lease_router_for
from app.hub.leases import LeaseRefused
from app.hub.on_behalf import MOST, deliveries_of, verify_read
from app.hub.revocations import Revoked, apply_revocations, refuse_if_revoked, verify_batch
from app.hub.staff import (
    StaffForbidden,
    StaffInvalid,
    StaffNotFound,
    StaffRefused,
    StaffState,
    StaffUnavailable,
    load_dashboard_key,
)
from app.hub.staff import router as staff_router
from app.hub.staff_accounts import router as staff_accounts_router
from app.hub.staff_intake import router as staff_intake_router
from app.hub.staff_kill import router as staff_kill_router

log = structlog.get_logger(__name__)

PREFIX = "/hub/v1"
#: The version a program says it is (H-12): recorded with its installation, never trusted.
CLIENT_VERSION = "Saba-Client-Version"
_NO_STORE = {"Cache-Control": "no-store"}
_ALGORITHMS = "EdDSA ES256"


@dataclass(frozen=True, slots=True)
class HubState:
    settings: HubSettings
    keys: WebsiteKeys
    replay: ReplayStore
    #: The hub's PostgreSQL (H-10); None when `SABA_HUB_DATABASE_URL` is not set.
    database: HubDatabase | None = None
    #: Live WebSocket connections and 90-second presence state (H-14).
    connections: ConnectionRegistry = field(default_factory=ConnectionRegistry)
    #: Where clients' sealed files wait for the worker (H-20); None: no intake here.
    intake: IntakeStore | None = None


def _state(request: Request) -> HubState:
    state: HubState = request.app.state.hub
    return state


def require_installation(request: Request) -> ProgramClaims:
    """The program calling: its website token checked, and its proof that it holds the key the
    token is bound to. Every program route depends on this."""
    state = _state(request)
    # The kill switch for everything (H-33): no program is served while it is on.
    if fleet_stopped(state.database):
        raise FleetStopped()
    authorization = request.headers.getlist("authorization")
    if len(authorization) != 1:
        raise Refused("not exactly one Authorization header")
    scheme, _, token = authorization[0].partition(" ")
    token = token.strip()
    if scheme.lower() != "dpop" or not token:
        raise Refused("not a DPoP-bound token")
    proofs = request.headers.getlist("dpop")
    if len(proofs) != 1:
        raise Refused("not exactly one DPoP proof", proof=True)
    claims = verify_access_token(
        token, keys=state.keys, issuer=state.settings.issuer, audience=state.settings.audience
    )
    verify_proof(
        proofs[0],
        method=request.method,
        # The hub's own address and the path: never the Host the client sent.
        url=state.settings.public_url + request.url.path,
        access_token=token,
        expected_jkt=claims.jkt,
        replay=state.replay,
        max_age=state.settings.dpop_max_age_seconds,
        clock_skew=state.settings.dpop_clock_skew_seconds,
    )
    if state.database is not None:
        # A contact (H-12): the installation recorded or kept up to date, and refused if it was
        # revoked or is recorded differently from what the token says.
        with state.database.session() as db:
            # Revoked on the website (HB-15): refused before anything of it is recorded.
            refuse_if_revoked(db, claims)
            record_contact(
                db,
                claims,
                address=request.client.host if request.client else None,
                version=reported_version(request.headers.get(CLIENT_VERSION)),
            )
            db.commit()
    return claims


class MissingScope(Exception):
    """A program whose token does not carry what a route needs (RFC 6750 §3.1): told which scope,
    since that is no secret, and answered 403, not 401 -- signing in again would not help."""

    def __init__(self, scope: str) -> None:
        super().__init__(scope)
        self.scope = scope


class NoDatabase(Exception):
    """A route that needs the hub's database, on a hub that has none."""


def require_scope(scope: str) -> Any:
    def check(caller: ProgramClaims = Depends(require_installation)) -> ProgramClaims:
        if not caller.allows(scope):
            raise MissingScope(scope)
        return caller

    return check


def require_any_scope(*scopes: str) -> Any:
    """A route a program reaches with any one of ``scopes`` -- a read that the scope to write
    also allows."""

    def check(caller: ProgramClaims = Depends(require_installation)) -> ProgramClaims:
        if not any(caller.allows(scope) for scope in scopes):
            raise MissingScope(scopes[0])
        return caller

    return check


#: How much one event may say about itself, as JSON: a status, a reason, a few ids -- not a file.
EVENT_DATA_MAX = 8192


class EventIn(BaseModel):
    """One event from an installation's outbox (D191, the spec's section 6.6 envelope)."""

    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=1, le=2**53)
    type: str = Field(pattern=r"^[a-z][a-z0-9_.]{1,63}$")
    ts: AwareDatetime
    subject: str | None = Field(default=None, max_length=128)
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("data")
    @classmethod
    def _small(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > EVENT_DATA_MAX:
            raise ValueError(f"data is larger than {EVENT_DATA_MAX} bytes")
        return value


class RevocationsIn(BaseModel):
    """A batch of revocations the website signed (HB-15)."""

    model_config = ConfigDict(extra="forbid")

    batch: str = Field(min_length=1, max_length=262144)


class EventsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[EventIn] = Field(min_length=1, max_length=MAX_BATCH)


router = APIRouter(prefix=PREFIX)


@router.get("/health")
def health() -> dict[str, str]:
    """Whether the hub answers. Says nothing else."""
    return {"status": "ok"}


@router.post("/events")
def post_events(
    body: EventsIn,
    request: Request,
    response: Response,
    caller: ProgramClaims = Depends(require_scope("hub:events")),
) -> dict[str, int]:
    """An installation's outbox, emptied (H-13): every event kept once, at the end of the one
    chain. The answer is the highest sequence held with nothing missing before it -- what the
    installation may drop from its outbox."""
    database = _state(request).database
    if database is None:
        raise NoDatabase()
    with database.session() as db:
        acked = append_batch(
            db,
            caller,
            [
                Incoming(
                    sequence=event.seq,
                    type=event.type,
                    occurred_at=event.ts,
                    subject=event.subject,
                    data=event.data,
                )
                for event in body.events
            ],
        )
        db.commit()
    response.headers.update(_NO_STORE)
    return {"acked": acked}


def _apply_revocations(state: HubState, batch: str) -> tuple[list[Revoked], int]:
    revoked = verify_batch(
        batch, keys=state.keys, issuer=state.settings.issuer, audience=state.settings.audience
    )
    if state.database is None:
        raise NoDatabase()
    with state.database.session() as db:
        new = apply_revocations(db, revoked)
        db.commit()
    return revoked, new


@router.post("/revocations")
async def post_revocations(
    body: RevocationsIn, request: Request, response: Response
) -> dict[str, int]:
    """The website's revocations (HB-15): sessions ended and installations revoked, in a batch it
    signed with its published key -- no program's token, and no secret: only the website can
    make one. Applied at once; a batch sent again changes nothing. Any open WebSocket for a
    revoked installation or session is notified and closed immediately (H-14)."""
    state = _state(request)
    # The batch's signature and the database, on a worker thread: an async route that did them
    # here would hold every WebSocket while it waited (D217).
    revoked, new = await asyncio.to_thread(_apply_revocations, state, body.batch)
    await state.connections.revoke(revoked)
    response.headers.update(_NO_STORE)
    return {"received": len(revoked), "new": new}


def _tenant_deliveries(state: HubState, assertion: str, limit: int) -> dict[str, Any]:
    read = verify_read(
        assertion,
        keys=state.keys,
        issuer=state.settings.issuer,
        audience=state.settings.audience,
        replay=state.replay,
    )
    if state.database is None:
        raise NoDatabase()
    with state.database.session() as db:
        answer = deliveries_of(db, read.tenant, limit)
        db.rollback()  # a read: nothing to keep
    return answer


@router.get("/tenant/deliveries")
async def get_tenant_deliveries(
    request: Request,
    response: Response,
    limit: int = Query(default=20, ge=1, le=MOST),
) -> dict[str, Any]:
    """A client's own deliveries, for the website's client portal (HB-18, D226): the website
    signs a read for the one tenant it asks about, with its published key; the answer is that
    tenant's batches and totals, read as that tenant. Nothing a program's token can call."""
    authorization = request.headers.getlist("authorization")
    if len(authorization) != 1:
        raise Refused("not exactly one Authorization header")
    scheme, _, assertion = authorization[0].partition(" ")
    if scheme.lower() != "bearer" or not assertion.strip():
        raise Refused("not a read the website signed")
    # The signature and the database, on a worker thread (D217).
    answer = await asyncio.to_thread(_tenant_deliveries, _state(request), assertion.strip(), limit)
    response.headers.update(_NO_STORE)
    return answer


@router.websocket("/connect")
async def connect_websocket(websocket: WebSocket) -> None:
    """The persistent real-time channel for a desktop installation (H-14)."""
    state: HubState = websocket.app.state.hub
    await handle_connect(websocket, state)


@router.get("/whoami")
def whoami(response: Response, caller: ProgramClaims = Depends(require_installation)) -> dict:
    """What the hub knows about the program calling: the first thing a desktop asks after it
    signs in, to see that its connection holds."""
    response.headers.update(_NO_STORE)
    return {
        "installation": caller.installation_id,
        "kind": caller.kind,
        "tenant": caller.tenant,
        "scopes": sorted(caller.scopes),
    }


def create_app(
    settings: HubSettings | None = None,
    *,
    keys: WebsiteKeys | None = None,
    replay: ReplayStore | None = None,
    database: HubDatabase | None = None,
) -> FastAPI:
    settings = settings or get_hub_settings()
    keys = keys or WebsiteKeys(
        fetch_from(settings.jwks_url),
        cache_seconds=settings.jwks_cache_seconds,
        refetch_seconds=settings.jwks_refetch_seconds,
        stale_grace_seconds=settings.jwks_stale_grace_seconds,
    )
    if database is None and settings.database_url is not None:
        database = HubDatabase(settings.database_url)
    if replay is None:
        # With a database, every hub process shares the proof ids it has seen; without one,
        # this process keeps its own -- right for one process, and only for one.
        replay = MemoryReplayStore() if database is None else PostgresReplayStore(database)
    app = FastAPI(title="Saba hub", docs_url=None, redoc_url=None, openapi_url=None)
    intake = IntakeStore(settings.intake_dir) if settings.intake_dir is not None else None
    app.state.hub = HubState(
        settings=settings, keys=keys, replay=replay, database=database, intake=intake
    )

    @app.exception_handler(Refused)
    async def _refused(request: Request, error: Refused) -> JSONResponse:
        log.info("hub.refused", reason=error.reason, path=request.url.path)
        code = "invalid_dpop_proof" if error.proof else "invalid_token"
        return JSONResponse(
            {"error": {"code": "UNAUTHORIZED", "message": "Sign in again."}},
            status_code=401,
            headers={"WWW-Authenticate": f'DPoP error="{code}", algs="{_ALGORITHMS}"', **_NO_STORE},
        )

    @app.exception_handler(MissingScope)
    async def _missing_scope(request: Request, error: MissingScope) -> JSONResponse:
        log.info("hub.missing_scope", scope=error.scope, path=request.url.path)
        return JSONResponse(
            {"error": {"code": "FORBIDDEN", "message": "This program may not do that."}},
            status_code=403,
            headers={
                "WWW-Authenticate": f'DPoP error="insufficient_scope", scope="{error.scope}"',
                **_NO_STORE,
            },
        )

    @app.exception_handler(NoDatabase)
    async def _no_database(request: Request, error: NoDatabase) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "UNAVAILABLE", "message": "The hub cannot keep this now."}},
            status_code=503,
            headers=_NO_STORE,
        )

    @app.exception_handler(IntakeRefused)
    async def _intake_refused(request: Request, error: IntakeRefused) -> JSONResponse:
        log.info("hub.intake_refused", code=error.code, path=request.url.path)
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message, **error.details}},
            status_code=error.status,
            headers=_NO_STORE,
        )

    @app.exception_handler(FleetStopped)
    async def _fleet_stopped(request: Request, error: FleetStopped) -> JSONResponse:
        return JSONResponse(
            {
                "error": {
                    "code": "STOPPED",
                    "message": "The hub has stopped every computer for now. Try again later.",
                }
            },
            status_code=503,
            headers={**_NO_STORE, "Retry-After": "60"},
        )

    @app.exception_handler(LeaseRefused)
    async def _lease_refused(request: Request, error: LeaseRefused) -> JSONResponse:
        log.info("hub.lease_refused", code=error.code, path=request.url.path)
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message, **error.details}},
            status_code=error.status,
            headers=_NO_STORE,
        )

    app.include_router(router)
    app.include_router(intake_router_for(require_scope, require_any_scope))
    app.include_router(lease_router_for(require_scope))
    return app


def create_staff_app(
    settings: HubSettings | None = None,
    *,
    replay: ReplayStore | None = None,
    database: HubDatabase | None = None,
) -> FastAPI:
    """The hub's second process (H-16, D220): the staff routes center's server reads for the
    people signed in there, and its health -- nothing a program calls. `python -m app.hub staff`
    serves it, on a network only center's server shares with it."""
    settings = settings or get_hub_settings()
    if database is None and settings.database_url is not None:
        database = HubDatabase(settings.database_url)
    if replay is None:
        replay = MemoryReplayStore() if database is None else PostgresReplayStore(database)
    key = (
        load_dashboard_key(settings.dashboard_public_key) if settings.dashboard_public_key else None
    )
    app = FastAPI(title="Saba hub staff", docs_url=None, redoc_url=None, openapi_url=None)
    # Center hands clients' files in through this process too (H-27, D234), when it is given
    # the intake's folder: the same one the programs' door writes to and the worker reads.
    intake = IntakeStore(settings.intake_dir) if settings.intake_dir is not None else None
    app.state.staff = StaffState(
        database=database, replay=replay, key=key, intake=intake, settings=settings
    )

    @app.exception_handler(StaffRefused)
    async def _refused(request: Request, error: StaffRefused) -> JSONResponse:
        log.info("hub.staff_refused", reason=error.reason, path=request.url.path)
        return JSONResponse(
            {"error": {"code": "UNAUTHORIZED", "message": "Center's assertion was not taken."}},
            status_code=401,
            headers=_NO_STORE,
        )

    @app.exception_handler(StaffForbidden)
    async def _forbidden(request: Request, error: StaffForbidden) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "FORBIDDEN", "message": "That change needs hub.manage."}},
            status_code=403,
            headers=_NO_STORE,
        )

    @app.exception_handler(StaffInvalid)
    async def _invalid(request: Request, error: StaffInvalid) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "INVALID", "message": "The hub does not take those values."}},
            status_code=422,
            headers=_NO_STORE,
        )

    @app.exception_handler(StaffNotFound)
    async def _not_found(request: Request, error: StaffNotFound) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "NOT_FOUND", "message": "The hub holds no such thing."}},
            status_code=404,
            headers=_NO_STORE,
        )

    @app.exception_handler(StaffUnavailable)
    async def _unavailable(request: Request, error: StaffUnavailable) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "UNAVAILABLE", "message": "The hub's staff view is not set up."}},
            status_code=503,
            headers=_NO_STORE,
        )

    health_router = APIRouter(prefix=PREFIX)
    health_router.add_api_route("/health", health, methods=["GET"])

    @app.exception_handler(IntakeRefused)
    async def _staff_intake_refused(request: Request, error: IntakeRefused) -> JSONResponse:
        log.info("hub.staff_intake_refused", code=error.code, path=request.url.path)
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message, **error.details}},
            status_code=error.status,
            headers=_NO_STORE,
        )

    @app.exception_handler(LeaseRefused)
    async def _staff_lease_refused(request: Request, error: LeaseRefused) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": error.code, "message": error.message}},
            status_code=error.status,
            headers=_NO_STORE,
        )

    app.include_router(health_router)
    app.include_router(staff_router)
    app.include_router(staff_accounts_router)
    app.include_router(staff_kill_router)
    app.include_router(staff_intake_router)
    return app
