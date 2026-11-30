"""Center hands a client's files to the hub (H-27, D234; the owner, 25 Nov 2026).

A client may send account files to center.sabamobela.com/upload with a key instead of with
their own program. Those files used to stay on center: a second store, which the hub knew nothing
of and no desktop could lease from. They come here now, and from here on are a client's batch
like any other -- the same tables, the same worker, the same file store, the same leases.

**Who carries them.** Center's server, over the network only it shares with this process, with
the assertion every staff request carries (`staff.verify_assertion`) -- and, for these routes,
the one permission that lets it write: ``hub.deliver``. Center gives that to its own hand-off
job and to nobody signed in, so a person at center reads what the hub holds and cannot write
files into it.

**Whose they are.** The tenant is in the path, and is center's to name: staff tied the key to
one client when they made it, and center reads the tenant from the key's own row, never from
what the sender said. Here the tenant must be one the hub knows and has not suspended; then
every step runs through `app.hub.intake`'s own functions as a `Sender` for that one tenant, so
each read and write is under row-level security **as that tenant** and no other. This process
may read every tenant's rows as staff; it writes a batch as the one tenant it was told, and the
database refuses a row for any other (`with check`), whatever the code asked.

**What arrives.** What a client's program sends: files already sealed to the hub's intake key
(D189), which this door cannot open, in pieces with a `Content-Range`, hashed when the last
piece lands. Center seals them as the program does. The same batch id with the same manifest is
the same batch, so a hand-off sent again after a dropped answer changes nothing.

``PUT /hub/v1/staff/tenants/{tenant}`` makes a client the hub has not met yet -- one who has
never signed in with the program, and so has no row -- so that a key can be tied to them. It
takes ``hub.manage``, as a client's limits do.

**The team's own files** (**D254**; the owner, 30 Nov 2026: a key for the team as well as for a
client). Staff may make a key on purpose for the team's own stock: what it sends is the team's,
as what a team member's desktop imports is (D235), and goes to the **house**. Such a key is
named here by the word ``house`` in the tenant's place, never by an id: the hub resolves the
word to its house itself (`app/hub/house.py`), so center never needs the house's id, and an id
-- a client's, pasted or chosen -- can never reach the house. A UUID that happens to be the
house's own is still refused below, as before. The batch is center's as any other
(``source`` ``center``, naming the key), only under the house.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text

from app.hub.db import as_staff
from app.hub.intake import (
    MAX_FILES,
    MAX_PIECE_BYTES,
    BatchIn,
    IntakeRefused,
    IntakeStore,
    Sender,
    abandon_batch,
    commit_batch,
    open_batch,
    parse_range,
    put_piece,
    read_batch,
    read_file,
)
from app.hub.staff import (
    STAFF_PREFIX,
    StaffCaller,
    StaffForbidden,
    StaffNotFound,
    StaffUnavailable,
    _state,
    require_staff,
)

#: What center's hand-off job holds, and what these routes ask for.
DELIVER = "hub.deliver"
SOURCE = "center"
#: The word a key made for the team's own stock is named by, in the tenant's place (**D254**).
HOUSE = "house"

_TENANT = re.compile(r"^[0-9a-fA-F-]{32,36}$")
_NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter(prefix=STAFF_PREFIX)


def _store(request: Request) -> IntakeStore:
    store: IntakeStore | None = _state(request).intake
    if store is None:
        # This process was started without the intake's folder: it reads, and takes no files.
        raise StaffUnavailable()
    return store


def _tenant_id(tenant: str) -> uuid.UUID:
    if not _TENANT.match(tenant):
        raise StaffNotFound()
    try:
        return uuid.UUID(tenant)
    except ValueError:
        raise StaffNotFound() from None


def sender_for(request: Request, caller: StaffCaller, tenant: str) -> Sender:
    """The sender center is for this tenant -- once center may deliver, and the hub knows the
    tenant and has not suspended it. Read as staff, in a transaction of its own: the writing
    that follows is the tenant's, and never under this one's wider sight."""
    if DELIVER not in caller.may:
        raise StaffForbidden()
    database = _state(request).database
    assert database is not None  # require_staff refused already
    if tenant == HOUSE:
        # A key staff made on purpose for the team (D254): the hub's own house, found or made
        # as a team desktop's first send finds or makes it. Never reached by an id.
        from app.hub.house import house_of

        house, status = house_of(database)
        if status != "active":
            raise IntakeRefused(403, "SUSPENDED", "The team's own store is suspended at the hub.")
        return Sender(tenant=house, source=SOURCE, name=caller.person[:80])
    tenant_id = _tenant_id(tenant)
    with database.session() as db:
        as_staff(db)
        known = db.execute(
            text("select status, kind from tenants where tenant_id = :tenant"),
            {"tenant": tenant_id},
        ).first()
        db.rollback()
    if known is None:
        raise StaffNotFound()
    if known.kind != "client":
        # The house is the team's own (D235): no client's files are put there, whatever id a
        # key was tied to.
        raise IntakeRefused(403, "NOT_A_CLIENT", "That is the team's own store, not a client.")
    if known.status != "active":
        raise IntakeRefused(403, "SUSPENDED", "This client is suspended at the hub.")
    return Sender(tenant=tenant_id, source=SOURCE, name=caller.person[:80])


@router.put("/tenants/{tenant}")
def know_tenant(
    tenant: str,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    """A client the hub has not met, made known, so that a key can be tied to them. Said again
    for one it knows, it changes nothing."""
    if "hub.manage" not in caller.may:
        raise StaffForbidden()
    tenant_id = _tenant_id(tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        as_staff(db)
        made = db.execute(
            text(
                "insert into tenants (tenant_id) values (:tenant) on conflict do nothing "
                "returning tenant_id"
            ),
            {"tenant": tenant_id},
        ).first()
        if made is not None:
            db.execute(
                text(
                    "insert into alerts (kind, tenant_id, message, seen_at, seen_by) "
                    "values ('tenant.made_known', :tenant, :message, now(), :who)"
                ),
                {
                    "tenant": tenant_id,
                    "message": f"Made known by {caller.person} at center, to tie a key to.",
                    "who": caller.person[:64],
                },
            )
        status = db.execute(
            text("select status from tenants where tenant_id = :tenant"), {"tenant": tenant_id}
        ).scalar_one()
        db.commit()
    response.headers.update(_NO_STORE)
    return {"tenant_id": str(tenant_id), "status": status, "created": made is not None}


@router.get("/intake/key")
def intake_key(
    request: Request, response: Response, caller: StaffCaller = Depends(require_staff)
) -> dict[str, str]:
    """What center seals a client's files to: the intake key's public half and its id (D189).
    Over the network center alone shares with this process, which is all center trusts for
    every other answer here."""
    if DELIVER not in caller.may:
        raise StaffForbidden()
    settings = _state(request).settings
    if settings is None or not settings.intake_public_key:
        raise StaffUnavailable()
    response.headers.update(_NO_STORE)
    return {"kid": settings.intake_kid, "public_key": settings.intake_public_key}


@router.post("/intake/{tenant}/batches", status_code=201)
def post_batch(
    tenant: str,
    body: BatchIn,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    store = _store(request)
    sender = sender_for(request, caller, tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        answer, new = open_batch(db, sender, body, store)
        db.commit()
    response.status_code = 201 if new else 200
    response.headers.update(_NO_STORE)
    return answer


@router.put("/intake/{tenant}/batches/{batch_id}/files/{position}")
async def put_file_piece(
    tenant: str,
    batch_id: uuid.UUID,
    position: int,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    if DELIVER not in caller.may:
        raise StaffForbidden()  # before a byte of the body is read
    if position < 0 or position >= MAX_FILES:
        raise IntakeRefused(404, "NOT_FOUND", "There is no such file in this batch.")
    declared = request.headers.get("content-length")
    if declared is None:
        raise IntakeRefused(411, "LENGTH_REQUIRED", "Send each piece with its Content-Length.")
    if not declared.isdigit() or int(declared) > MAX_PIECE_BYTES:
        raise IntakeRefused(
            413, "TOO_LARGE", f"A piece is at most {MAX_PIECE_BYTES // 1024**2} MiB."
        )
    body = await request.body()
    span = parse_range(request.headers.get("content-range"), len(body))
    store = _store(request)
    database = _state(request).database
    assert database is not None

    def work() -> dict[str, Any]:
        sender = sender_for(request, caller, tenant)
        with database.session() as db:
            try:
                answer = put_piece(db, sender, batch_id, position, span, body, store)
            except IntakeRefused as refused:
                if refused.code == "CHECKSUM":
                    db.commit()  # the reset is kept: the file starts again from nothing
                raise
            db.commit()
            return answer

    # The disk and the database, off the event loop (D217).
    answer = await asyncio.to_thread(work)
    response.headers.update(_NO_STORE)
    return answer


@router.get("/intake/{tenant}/batches/{batch_id}/files/{position}")
def get_file_piece(
    tenant: str,
    batch_id: uuid.UUID,
    position: int,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    sender = sender_for(request, caller, tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        answer = read_file(db, sender, batch_id, position)
    response.headers.update(_NO_STORE)
    return answer


@router.post("/intake/{tenant}/batches/{batch_id}/commit")
def post_commit(
    tenant: str,
    batch_id: uuid.UUID,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    sender = sender_for(request, caller, tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        answer = commit_batch(db, sender, batch_id)
        db.commit()
    response.headers.update(_NO_STORE)
    return answer


@router.post("/intake/{tenant}/batches/{batch_id}/abandon")
def post_abandon(
    tenant: str,
    batch_id: uuid.UUID,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    store = _store(request)
    sender = sender_for(request, caller, tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        answer = abandon_batch(db, sender, batch_id, store)
        db.commit()
    response.headers.update(_NO_STORE)
    return answer


@router.get("/intake/{tenant}/batches/{batch_id}")
def get_batch(
    tenant: str,
    batch_id: uuid.UUID,
    request: Request,
    response: Response,
    caller: StaffCaller = Depends(require_staff),
) -> dict[str, Any]:
    sender = sender_for(request, caller, tenant)
    database = _state(request).database
    assert database is not None
    with database.session() as db:
        answer = read_batch(db, sender, batch_id)
    response.headers.update(_NO_STORE)
    return answer
