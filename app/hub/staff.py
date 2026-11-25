"""The staff API (H-16, D220): what center.sabamobela.com's server reads from the hub for the
people signed in there -- a summary, the installations, the event log.

**Served by a process of its own.** `python -m app.hub staff` (`hub-staff`, port 8771) has these
routes and its health and nothing else; the programs' hub (`python -m app.hub`) has none of them.
On the server `hub-staff` is on two networks only: the hub's database's (`hub-db`) and
`center-hub`, which center's server alone shares with it. Nothing on the proxy's network -- the
internet, a desktop, the website -- reaches it.

**Who is asking.** Every request carries `Authorization: Bearer <assertion>`: a JWT center's
server signs with its own Ed25519 key for the person signed in there (`iss` `center-dashboard`,
`aud` `saba-hub-staff`, `sub` the person, `iat`, an `exp` at most two minutes later, a `jti`
used once). The hub holds the public half (`SABA_HUB_DASHBOARD_PUBLIC_KEY`), keeps each `jti` in
the replay store the DPoP proofs use, and refuses in one sentence otherwise. Center decides who
may ask (`hub.read`); the hub decides that it was center that asked, and when.

**What it reads, it reads as staff** (D188, D199): every tenant's rows, and nothing is written.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.hub.auth.dpop import ReplayStore
from app.hub.db import HubDatabase, as_staff
from app.hub.events import read_chain

STAFF_PREFIX = "/hub/v1/staff"
STAFF_AUDIENCE = "saba-hub-staff"
DASHBOARD_ISSUER = "center-dashboard"
ALGORITHM = "EdDSA"
#: An assertion is for one request: two minutes is the longest it may live.
MAX_LIFE_SECONDS = 120
#: How far ahead of the hub's clock an assertion may say it was made, and how late it may come.
CLOCK_SKEW_SECONDS = 5
#: Seen within this long is *online*: a heartbeat every 30 s, written at most once a minute
#: (H-12), and 90 s of silence before the hub closes the socket (H-14).
ONLINE_WITHIN_SECONDS = 150
#: No page of installations or of the log is larger than this.
PAGE_MAX = 200

_PERSON = re.compile(r"^[A-Za-z0-9_.:@-]{1,64}$")
_ASSERTION_ID = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_INSTALLATION = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EVENT_TYPE = re.compile(r"^[a-z][a-z0-9_.]{1,63}$")
_NO_STORE = {"Cache-Control": "no-store"}


class StaffRefused(Exception):
    """An assertion the hub does not take. The reason is logged, never sent."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class StaffNotFound(Exception):
    """A staff read of something the hub does not hold."""


class StaffForbidden(Exception):
    """A change the person asking may not make: center did not say they may."""


class StaffInvalid(Exception):
    """A change whose values the hub does not take."""


class StaffUnavailable(Exception):
    """`hub-staff` without its database or without the dashboard's key: it can answer nobody."""


@dataclass(frozen=True, slots=True)
class StaffCaller:
    """Who center says is asking: the person signed in there, the assertion's own id, and what
    center says they may change here (H-24: ``hub.manage``)."""

    person: str
    assertion_id: str
    may: frozenset[str] = frozenset()


#: What an assertion may say its person can change at the hub. ``hub.deliver`` is not a
#: person's: center gives it to its own hand-off job, which carries a client's files in from
#: center.sabamobela.com/upload (`staff_intake.py`, D234).
CHANGES = frozenset({"hub.manage", "hub.assign", "hub.stop", "hub.deliver"})


@dataclass(frozen=True, slots=True)
class StaffState:
    database: HubDatabase | None
    replay: ReplayStore
    key: Ed25519PublicKey | None
    #: Where sealed files wait for the worker, when this process may take them from center
    #: (H-27); None: it reads, and takes no files.
    intake: Any = None
    #: The hub's settings, for the intake key's public half.
    settings: Any = None


def load_dashboard_key(value: str) -> Ed25519PublicKey:
    """Center's public key, as `deploy/deploy.sh` writes it: a PEM, base64-encoded on one line
    (a PEM as it is is taken too)."""
    pem = value.strip()
    if not pem.startswith("-----BEGIN"):
        try:
            pem = base64.b64decode(pem, validate=True).decode("ascii")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            raise ValueError("the dashboard's key is neither a PEM nor a base64 PEM") from None
    key = load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("the dashboard's key is not an Ed25519 public key")
    return key


def verify_assertion(
    token: str, *, key: Ed25519PublicKey, replay: ReplayStore, now: float | None = None
) -> StaffCaller:
    """The person a genuine, fresh, never-seen assertion from center names; otherwise refused."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise StaffRefused("the assertion cannot be read") from None
    # The algorithm is the hub's to choose: only EdDSA is ever checked.
    if header.get("alg") != ALGORITHM:
        raise StaffRefused("the assertion is not signed with EdDSA")
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            audience=STAFF_AUDIENCE,
            issuer=DASHBOARD_ISSUER,
            options={"require": ["iss", "aud", "sub", "iat", "exp", "jti"]},
            leeway=CLOCK_SKEW_SECONDS,
        )
    except jwt.ExpiredSignatureError:
        raise StaffRefused("the assertion has expired") from None
    except jwt.PyJWTError as error:
        raise StaffRefused(f"the assertion is refused: {type(error).__name__}") from None
    issued, expires = claims["iat"], claims["exp"]
    if not isinstance(issued, int | float) or not isinstance(expires, int | float):
        raise StaffRefused("the assertion's times are not times")
    current = time.time() if now is None else now
    if issued > current + CLOCK_SKEW_SECONDS:
        raise StaffRefused("the assertion says it was made in the future")
    if expires <= issued or expires - issued > MAX_LIFE_SECONDS:
        raise StaffRefused("the assertion lives longer than one request needs")
    person, assertion_id = claims["sub"], claims["jti"]
    if not isinstance(person, str) or not _PERSON.match(person):
        raise StaffRefused("the assertion names nobody the hub can record")
    if not isinstance(assertion_id, str) or not _ASSERTION_ID.match(assertion_id):
        raise StaffRefused("the assertion's id is not an id")
    # Kept as long as the assertion could still be taken, in the store DPoP proofs use; the
    # prefix keeps the two kinds of id apart.
    if not replay.first_use(
        f"staff:{assertion_id}", keep_for=MAX_LIFE_SECONDS + CLOCK_SKEW_SECONDS
    ):
        raise StaffRefused("the assertion was used before")
    may = claims.get("may", [])
    if not isinstance(may, list) or not all(isinstance(item, str) for item in may):
        raise StaffRefused("the assertion's permissions are not a list of names")
    return StaffCaller(person=person, assertion_id=assertion_id, may=frozenset(may) & CHANGES)


def _state(request: Request) -> StaffState:
    state: StaffState = request.app.state.staff
    return state


def require_staff(request: Request) -> StaffCaller:
    """Center, asking for a person signed in there. Every staff route depends on this."""
    state = _state(request)
    if state.key is None or state.database is None:
        raise StaffUnavailable()
    authorization = request.headers.getlist("authorization")
    if len(authorization) != 1:
        raise StaffRefused("not exactly one Authorization header")
    scheme, _, token = authorization[0].partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise StaffRefused("not a bearer assertion")
    return verify_assertion(token.strip(), key=state.key, replay=state.replay)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _read(request: Request) -> AbstractContextManager[Session]:
    """One transaction for the request, rolled back at its end: nothing here writes."""
    database = _state(request).database
    assert database is not None  # require_staff refused already
    return database.session()


router = APIRouter(prefix=STAFF_PREFIX)


@router.get("/overview")
def overview(
    request: Request, response: Response, _: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    """The fleet and the log in numbers: installations (and how many are online), tenants, the
    log's entries today, this week and in all, the types seen today, and a day by day count."""
    with _read(request) as db:
        as_staff(db)
        fleet = (
            db.execute(
                text(
                    "select count(*) as total, "
                    "count(*) filter (where kind = 'client') as clients, "
                    "count(*) filter (where kind = 'team') as team, "
                    "count(*) filter (where state = 'active' and last_seen_at > "
                    "now() - make_interval(secs => :online)) as online, "
                    "count(*) filter (where state <> 'active') as revoked, "
                    "count(*) filter (where first_seen_at > now() - interval '7 days') as new_7d "
                    "from installations"
                ),
                {"online": ONLINE_WITHIN_SECONDS},
            )
            .one()
            ._mapping
        )
        tenants = db.execute(text("select count(*) from tenants")).scalar_one()
        recent = (
            db.execute(
                text(
                    "select count(*) filter (where recorded_at >= date_trunc('day', now())) "
                    "as today, count(*) as week, max(recorded_at) as last "
                    "from events where recorded_at >= now() - interval '7 days'"
                )
            )
            .one()
            ._mapping
        )
        head = db.execute(
            text("select last_chain_seq from event_chain_head where id = 1")
        ).scalar_one_or_none()
        types_today = db.execute(
            text(
                "select type, count(*) as n from events "
                "where recorded_at >= date_trunc('day', now()) "
                "group by type order by n desc, type limit 8"
            )
        ).all()
        days = db.execute(
            text(
                "select date_trunc('day', recorded_at) as day, count(*) as n from events "
                "where recorded_at >= date_trunc('day', now()) - interval '13 days' "
                "group by 1 order by 1"
            )
        ).all()
        # H-25: what clients sent, and what the worker kept.
        stock = (
            db.execute(
                text(
                    "select count(*) filter (where created_at >= date_trunc('day', now())) as today, "
                    "count(*) filter (where created_at >= now() - interval '7 days') as week, "
                    "count(*) filter (where created_at >= now() - interval '30 days') as month, "
                    "count(*) filter (where state = 'available') as available, "
                    "count(*) filter (where state = 'quarantined') as quarantined, "
                    "count(*) as total from accounts"
                )
            )
            .one()
            ._mapping
        )
        countries = db.execute(
            text(
                "select coalesce(country, '??') as country, count(*) as n from accounts "
                "where state = 'available' group by 1 order by n desc, 1 limit 10"
            )
        ).all()
        deliveries = (
            db.execute(
                text(
                    "select count(*) filter (where state in ('received', 'processing')) as waiting, "
                    "count(*) filter (where state = 'open') as open, "
                    "count(*) filter (where state = 'failed' and created_at > now() - interval '7 days') "
                    "as failed_7d from intake_batches"
                )
            )
            .one()
            ._mapping
        )
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "installations": {
            "total": int(fleet["total"]),
            "clients": int(fleet["clients"]),
            "team": int(fleet["team"]),
            "online": int(fleet["online"]),
            "revoked": int(fleet["revoked"]),
            "new_7d": int(fleet["new_7d"]),
        },
        "tenants": int(tenants),
        "events": {
            "today": int(recent["today"]),
            "last_7_days": int(recent["week"]),
            "all": int(head or 0),
            "last_at": _iso(recent["last"]),
            "types_today": [{"type": row.type, "count": int(row.n)} for row in types_today],
            "by_day": [{"day": row.day.date().isoformat(), "count": int(row.n)} for row in days],
        },
        "online_within_seconds": ONLINE_WITHIN_SECONDS,
        "accounts": {
            "today": int(stock["today"]),
            "last_7_days": int(stock["week"]),
            "last_30_days": int(stock["month"]),
            "available": int(stock["available"]),
            "quarantined": int(stock["quarantined"]),
            "total": int(stock["total"]),
            "by_country": [{"country": row.country, "count": int(row.n)} for row in countries],
        },
        "deliveries": {
            "waiting": int(deliveries["waiting"]),
            "open": int(deliveries["open"]),
            "failed_7d": int(deliveries["failed_7d"]),
        },
    }


_BATCH_STATES = ("open", "received", "processing", "done", "failed")


def _batch_row(row: Any) -> dict[str, Any]:
    return {
        "batch_id": str(row.batch_id),
        "tenant_id": str(row.tenant_id),
        "installation_id": row.installation_id,
        # Who carried it in (D234): the client's own program, or center for a key of theirs.
        "source": row.source,
        "sender": row.sender,
        "state": row.state,
        "note": row.note,
        "file_count": int(row.file_count),
        "total_bytes": int(row.total_bytes),
        "created_at": _iso(row.created_at),
        "committed_at": _iso(row.committed_at),
        "finished_at": _iso(row.finished_at),
        "accepted": int(row.accepted),
        "duplicate": int(row.duplicate),
        "rejected": int(row.rejected),
        "quarantined": int(row.quarantined),
        "error": row.error,
    }


_BATCH_COLUMNS = (
    "batch_id, tenant_id, installation_id, source, sender, state, note, file_count, total_bytes, "
    "created_at, "
    "committed_at, finished_at, accepted, duplicate, rejected, quarantined, error"
)


@router.get("/deliveries")
def deliveries(
    request: Request,
    response: Response,
    state: str | None = Query(default=None, pattern="^(open|received|processing|done|failed)$"),
    tenant: str | None = Query(default=None, max_length=36),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    offset: int = Query(default=0, ge=0, le=100_000),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """Every client's batches, newest first (H-25): where each is, and how its accounts came
    out. Filtered by state and by client."""
    where: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if state is not None:
        where.append("state = :state")
        params["state"] = state
    if tenant:
        if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", tenant):
            where.append("false")
        else:
            where.append("cast(tenant_id as text) = lower(:tenant)")
            params["tenant"] = tenant
    clause = (" where " + " and ".join(where)) if where else ""
    with _read(request) as db:
        as_staff(db)
        total = db.execute(
            text(f"select count(*) from intake_batches{clause}"), params
        ).scalar_one()
        rows = db.execute(
            text(
                f"select {_BATCH_COLUMNS} from intake_batches{clause} "
                "order by created_at desc, batch_id limit :limit offset :offset"
            ),
            params,
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {"total": int(total), "items": [_batch_row(row) for row in rows]}


@router.get("/deliveries/{batch_id}")
def delivery(
    batch_id: str,
    request: Request,
    response: Response,
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """One batch: its files by state, and the ones that did not go well, with the reason."""
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", batch_id):
        raise StaffNotFound()
    with _read(request) as db:
        as_staff(db)
        row = db.execute(
            text(
                f"select {_BATCH_COLUMNS} from intake_batches where cast(batch_id as text) = lower(:id)"
            ),
            {"id": batch_id},
        ).first()
        if row is None:
            raise StaffNotFound()
        files = dict(
            db.execute(
                text(
                    "select state, count(*) from intake_files where batch_id = :id group by state"
                ),
                {"id": row.batch_id},
            ).all()
        )
        problems = db.execute(
            text(
                "select position, name, state, reason from intake_files "
                "where batch_id = :id and state in ('rejected', 'quarantined', 'duplicate') "
                "order by position limit 200"
            ),
            {"id": row.batch_id},
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        **_batch_row(row),
        "files": {
            name: int(files.get(name, 0))
            for name in ("pending", "received", "accepted", "duplicate", "rejected", "quarantined")
        },
        "problems": [
            {"position": int(p.position), "name": p.name, "state": p.state, "reason": p.reason}
            for p in problems
        ],
    }


@router.get("/installations")
def installations(
    request: Request,
    response: Response,
    kind: str | None = Query(default=None, pattern="^(client|team)$"),
    state: str | None = Query(default=None, pattern="^(active|revoked|online)$"),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    offset: int = Query(default=0, ge=0, le=100_000),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """Every installation the hub has met, the online ones first, then by when each was last
    seen. Filtered by kind, by state (*online* included) and by a piece of its id, tenant or
    address."""
    where: list[str] = []
    params: dict[str, Any] = {"online": ONLINE_WITHIN_SECONDS, "limit": limit, "offset": offset}
    if kind is not None:
        where.append("kind = :kind")
        params["kind"] = kind
    if state == "online":
        where.append("state = 'active' and last_seen_at > now() - make_interval(secs => :online)")
    elif state is not None:
        where.append("state = :state")
        params["state"] = state
    if q:
        where.append(
            "(installation_id ilike :q or cast(tenant_id as text) ilike :q "
            "or coalesce(last_address, '') ilike :q)"
        )
        params["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    clause = (" where " + " and ".join(where)) if where else ""
    with _read(request) as db:
        as_staff(db)
        total = db.execute(text(f"select count(*) from installations{clause}"), params).scalar_one()
        rows = db.execute(
            text(
                "select installation_id, tenant_id, kind, client_version, first_seen_at, "
                "last_seen_at, last_address, state, revoked_at, revoke_reason, "
                "(state = 'active' and last_seen_at > now() - make_interval(secs => :online)) "
                f"as online from installations{clause} "
                "order by online desc, last_seen_at desc, installation_id "
                "limit :limit offset :offset"
            ),
            params,
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "total": int(total),
        "items": [
            {
                "installation_id": row.installation_id,
                "tenant_id": str(row.tenant_id) if row.tenant_id is not None else None,
                "kind": row.kind,
                "version": row.client_version,
                "first_seen_at": _iso(row.first_seen_at),
                "last_seen_at": _iso(row.last_seen_at),
                "last_address": row.last_address,
                "state": row.state,
                "revoked_at": _iso(row.revoked_at),
                "revoke_reason": row.revoke_reason,
                "online": bool(row.online),
            }
            for row in rows
        ],
    }


@router.get("/events")
def events(
    request: Request,
    response: Response,
    type: str | None = Query(default=None, max_length=64),
    installation: str | None = Query(default=None, max_length=64),
    tenant: str | None = Query(default=None, max_length=36),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """The log, newest first: a page of entries, and the cursor for the page before it (pass it
    back as `before`). Filtered by type (a prefix ending in `.` takes a family: `sale.`), by
    installation and by tenant."""
    where: list[str] = []
    params: dict[str, Any] = {"limit": limit}
    if type:
        family = type.endswith(".")
        if not _EVENT_TYPE.match(type.rstrip(".")):
            where.append("false")
        elif family:
            where.append("type like :type")
            params["type"] = type.replace("_", "\\_") + "%"
        else:
            where.append("type = :type")
            params["type"] = type
    if installation:
        if not _INSTALLATION.match(installation):
            where.append("false")
        else:
            where.append("installation_id = :installation")
            params["installation"] = installation
    if tenant:
        if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", tenant):
            where.append("false")
        else:
            where.append("cast(tenant_id as text) = lower(:tenant)")
            params["tenant"] = tenant
    if before is not None:
        where.append("chain_seq < :before")
        params["before"] = before
    clause = (" where " + " and ".join(where)) if where else ""
    with _read(request) as db:
        as_staff(db)
        rows = db.execute(
            text(
                "select chain_seq, recorded_at, occurred_at, tenant_id, installation_id, "
                "account_id, sequence, type, subject, data "
                f"from events{clause} order by recorded_at desc, chain_seq desc limit :limit"
            ),
            params,
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    items = [
        {
            "chain_seq": int(row.chain_seq),
            "recorded_at": _iso(row.recorded_at),
            "occurred_at": _iso(row.occurred_at),
            "tenant_id": str(row.tenant_id) if row.tenant_id is not None else None,
            "installation_id": row.installation_id,
            "account_id": str(row.account_id),
            "sequence": int(row.sequence),
            "type": row.type,
            "subject": row.subject,
            "data": row.data,
        }
        for row in rows
    ]
    more = len(items) == limit
    return {"items": items, "before": items[-1]["chain_seq"] if more and items else None}


@router.get("/events/verify")
def verify(
    request: Request, response: Response, _: StaffCaller = Depends(require_staff)
) -> dict[str, Any]:
    """The whole chain checked from its first entry (D201): whether every link holds, and if one
    does not, which. On demand only -- it reads every entry."""
    from app.hub.events import check_anchors

    with _read(request) as db:
        as_staff(db)
        broken = read_chain(db)
        moved = check_anchors(db)
        head = db.execute(
            text("select last_chain_seq from event_chain_head where id = 1")
        ).scalar_one_or_none()
        anchors = db.execute(text("select count(*) from chain_anchors")).scalar_one()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "ok": broken is None and moved is None,
        "broken_at": broken,
        "entries": int(head or 0),
        "anchors": int(anchors),
        "anchor_broken": moved,
    }


@router.get("/anchors")
def anchors(
    request: Request,
    response: Response,
    limit: int = Query(default=30, ge=1, le=PAGE_MAX),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """The log's daily anchors, newest first (H-41): for center to copy away from the hub."""
    with _read(request) as db:
        as_staff(db)
        rows = db.execute(
            text(
                "select day, chain_seq, chain_hash, made_at from chain_anchors "
                "order by day desc limit :limit"
            ),
            {"limit": limit},
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "items": [
            {
                "day": row.day.isoformat(),
                "chain_seq": int(row.chain_seq),
                "chain_hash": row.chain_hash,
                "made_at": _iso(row.made_at),
            }
            for row in rows
        ]
    }


# ------------------------------------------------------------------ clients and their limits (H-24)


@router.get("/tenants")
def tenants(
    request: Request,
    response: Response,
    limit: int = Query(default=100, ge=1, le=PAGE_MAX),
    offset: int = Query(default=0, ge=0, le=100_000),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """Every client the hub has met: its computers, its batches this month, its accounts, and
    the limits it works under (the hub's, with what staff changed)."""
    from app.hub.intake import clean_limits, default_limits

    with _read(request) as db:
        as_staff(db)
        total = db.execute(text("select count(*) from tenants")).scalar_one()
        rows = db.execute(
            text(
                "select t.tenant_id, t.status, t.kind, t.created_at, t.limits, "
                "(select count(*) from installations i where i.tenant_id = t.tenant_id) as computers, "
                "(select count(*) from intake_batches b where b.tenant_id = t.tenant_id "
                "and b.created_at >= now() - interval '30 days') as batches_30d, "
                "(select count(*) from accounts a where a.tenant_id = t.tenant_id) as accounts, "
                "(select max(b.created_at) from intake_batches b where b.tenant_id = t.tenant_id) "
                "as last_batch_at "
                "from tenants t order by t.created_at desc limit :limit offset :offset"
            ),
            {"limit": limit, "offset": offset},
        ).all()
        db.rollback()
    defaults = default_limits()
    response.headers.update(_NO_STORE)
    return {
        "total": int(total),
        "defaults": defaults,
        "items": [
            {
                "tenant_id": str(row.tenant_id),
                "status": row.status,
                # `house` for the team's own tenant (D235): no client, no website account.
                "kind": row.kind,
                "created_at": _iso(row.created_at),
                "computers": int(row.computers),
                "batches_30d": int(row.batches_30d),
                "accounts": int(row.accounts),
                "last_batch_at": _iso(row.last_batch_at),
                "own_limits": clean_limits(row.limits),
                "limits": {**defaults, **clean_limits(row.limits)},
            }
            for row in rows
        ],
    }


@router.put("/tenants/{tenant}/limits")
async def set_limits(
    tenant: str,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """A client's own limits, set by a person center says may (``hub.manage``). A name left out
    goes back to the hub's default; a value past its ceiling is refused."""
    from app.hub.intake import CEILINGS, clean_limits, default_limits

    if "hub.manage" not in caller.may:
        raise StaffForbidden()
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", tenant):
        raise StaffNotFound()
    try:
        body = await request.json()
    except ValueError:
        raise StaffInvalid() from None
    asked = body.get("limits") if isinstance(body, dict) else None
    if not isinstance(asked, dict) or set(asked) - set(CEILINGS):
        raise StaffInvalid()
    own = clean_limits(asked)
    if len(own) != len(asked):
        raise StaffInvalid()
    state = _state(request)
    assert state.database is not None

    def work() -> bool:
        with state.database.session() as db:  # type: ignore[union-attr]
            as_staff(db)
            changed = db.execute(
                text(
                    "update tenants set limits = cast(:limits as jsonb) "
                    "where cast(tenant_id as text) = lower(:tenant)"
                ),
                {"limits": json.dumps(own), "tenant": tenant},
            ).rowcount
            if changed:
                db.execute(
                    text(
                        "insert into alerts (kind, tenant_id, message, seen_at, seen_by) "
                        "values ('limits.changed', cast(:tenant as uuid), :message, now(), :who)"
                    ),
                    {
                        "tenant": tenant.lower(),
                        "message": f"Limits set by {caller.person}: "
                        + (", ".join(f"{k}={v}" for k, v in sorted(own.items())) or "the hub's"),
                        "who": caller.person[:64],
                    },
                )
            db.commit()
            return bool(changed)

    import asyncio

    if not await asyncio.to_thread(work):
        raise StaffNotFound()
    response.headers.update(_NO_STORE)
    return {"tenant_id": tenant.lower(), "own_limits": own, "limits": {**default_limits(), **own}}


# ------------------------------------------------------------------ alerts (H-24, H-34)


@router.get("/alerts")
def alerts(
    request: Request,
    response: Response,
    unseen: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=PAGE_MAX),
    _: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """What staff should know, newest first: the unseen ones, or all."""
    clause = " where seen_at is null" if unseen else ""
    with _read(request) as db:
        as_staff(db)
        waiting = db.execute(text("select count(*) from alerts where seen_at is null")).scalar_one()
        rows = db.execute(
            text(
                "select alert_id, kind, tenant_id, installation_id, message, created_at, seen_at, "
                f"seen_by from alerts{clause} order by created_at desc, alert_id desc limit :limit"
            ),
            {"limit": limit},
        ).all()
        db.rollback()
    response.headers.update(_NO_STORE)
    return {
        "unseen": int(waiting),
        "items": [
            {
                "alert_id": int(row.alert_id),
                "kind": row.kind,
                "tenant_id": str(row.tenant_id) if row.tenant_id is not None else None,
                "installation_id": row.installation_id,
                "message": row.message,
                "created_at": _iso(row.created_at),
                "seen_at": _iso(row.seen_at),
                "seen_by": row.seen_by,
            }
            for row in rows
        ],
    }


@router.post("/alerts/{alert_id}/seen")
def alert_seen(
    alert_id: int,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """An alert marked seen, and by whom. Seen twice is seen once."""
    state = _state(request)
    assert state.database is not None
    with state.database.session() as db:
        as_staff(db)
        found = db.execute(
            text(
                "update alerts set seen_at = coalesce(seen_at, now()), "
                "seen_by = coalesce(seen_by, :who) where alert_id = :id returning alert_id"
            ),
            {"id": alert_id, "who": caller.person[:64]},
        ).first()
        db.commit()
    if found is None:
        raise StaffNotFound()
    response.headers.update(_NO_STORE)
    return {"alert_id": alert_id, "seen": True}
