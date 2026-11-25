"""Intake (H-20, D189, the spec's 6.2): a client's program sends a batch of account files.

The app has already **sealed** every file to the hub's intake key on the client's PC (D189):
what arrives here is ciphertext the hub's door cannot read, and is kept as it came until the
sandboxed worker opens it (H-21) and the file store keeps it under a key of its own (H-22).

The steps, each a route with the client's token and a fresh DPoP proof:

1. ``POST /hub/v1/intake/batches`` -- the app's own batch id (a UUID) and the manifest: each
   file's opaque name, size and SHA-256. The same id with the same manifest is the same batch,
   sent again after a dropped answer; with another manifest it is refused.
2. ``PUT /hub/v1/intake/batches/{batch}/files/{position}`` with ``Content-Range`` -- the file in
   pieces of at most 8 MiB, each starting where the hub got to. A piece sent again changes
   nothing. A file whose last piece arrives is hashed: a wrong SHA-256 throws the file away and
   says so, to be sent again.
3. ``GET .../files/{position}`` -- how far the hub got: where to resume after a dropped line.
4. ``POST /hub/v1/intake/batches/{batch}/commit`` -- every file there: the batch is *received*
   and waits for the worker. ``POST .../abandon`` lets an open batch go.
5. ``GET /hub/v1/intake/batches/{batch}`` and ``GET /hub/v1/intake/batches`` -- where each batch
   is, and how its accounts came out.

Every read and write runs **as the client's tenant** (D188): row-level security keeps one
client's batches from another, whatever the code asks. Limits hold at every step (H-24 makes
them each client's own): files and bytes per batch, bytes per file and per piece, open batches
per installation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.hub.auth.tokens import ProgramClaims
from app.hub.db import HubDatabase, as_tenant
from app.hub.models import IntakeBatch, IntakeFile
from app.hub.sealing import b64, secret_key

INTAKE_PREFIX = "/hub/v1/intake"
#: What one batch, one file and one piece may be.
MAX_FILES = 100_000
MAX_BATCH_BYTES = 2 * 1024**3
MAX_FILE_BYTES = 64 * 1024**2
MAX_PIECE_BYTES = 8 * 1024**2
#: Batches an installation may have open at once.
MAX_OPEN_BATCHES = 5
#: Batches a day, per client and per computer, unless staff say otherwise (H-24).
BATCHES_PER_DAY = 50
BATCHES_PER_DAY_PER_COMPUTER = 20
#: What staff may raise a client's limits to, and no further.
CEILINGS = {
    "files_per_batch": MAX_FILES,
    "bytes_per_batch": 8 * 1024**3,
    "batches_per_day": 10_000,
    "batches_per_day_per_computer": 10_000,
    "open_batches_per_computer": 50,
}
LIMIT_NAMES = tuple(CEILINGS)
#: How many of a batch's problem files a status lists.
PROBLEMS_LISTED = 100

_NAME = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RANGE = re.compile(r"^bytes (\d{1,12})-(\d{1,12})/(\d{1,12})$")
_NO_STORE = {"Cache-Control": "no-store"}
_FINISHED_FILE_STATES = ("received", "accepted", "duplicate", "rejected", "quarantined")


class IntakeRefused(Exception):
    """A step the hub will not take, said in one sentence a person can act on."""

    def __init__(self, status: int, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


class FileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    size: int = Field(ge=0, le=MAX_FILE_BYTES)
    sha256: str = Field(min_length=64, max_length=64)

    @field_validator("name")
    @classmethod
    def _plain(cls, value: str) -> str:
        if not _NAME.match(value) or value in (".", ".."):
            raise ValueError("a name is letters, digits, '.', '_' or '-'")
        return value

    @field_validator("sha256")
    @classmethod
    def _hex(cls, value: str) -> str:
        value = value.lower()
        if not _SHA256.match(value):
            raise ValueError("not a SHA-256 in hex")
        return value


class BatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID
    files: list[FileIn] = Field(min_length=1, max_length=MAX_FILES)
    note: str | None = Field(default=None, max_length=200)

    @field_validator("files")
    @classmethod
    def _names_once(cls, files: list[FileIn]) -> list[FileIn]:
        if len({file.name for file in files}) != len(files):
            raise ValueError("two files have the same name")
        return files


@dataclass(frozen=True, slots=True)
class IntakeStore:
    """Where the sealed files wait for the worker: one folder per tenant and batch."""

    root: Path

    def staging(self, tenant: uuid.UUID, batch: uuid.UUID) -> Path:
        return self.root / "staging" / str(tenant) / str(batch)

    def piece_file(self, tenant: uuid.UUID, batch: uuid.UUID, position: int) -> Path:
        return self.staging(tenant, batch) / f"{position:06d}.sealed"


@dataclass(frozen=True, slots=True)
class Sender:
    """Who a batch comes from, and whose it is (D234).

    A client's own program is the sender it always was: the tenant its token names, its
    computer, and the person signed in there. Center's server is another (`source` `center`):
    it hands over files a client sent to center.sabamobela.com/upload with a key staff tied to
    that client, so it names the tenant and the key, and no computer or person. A team member's
    desktop is the third (`source` `team`, D235): it sends what it imported, its token names no
    tenant, and the hub puts it under the house (`app/hub/house.py`).

    The steps below take a `Sender` and nothing wider. Whoever builds one has already decided
    the tenant -- from a client's token, or from center's signed word for one tenant -- and
    every step then works under row-level security as that tenant alone.
    """

    tenant: uuid.UUID
    source: str = "client"
    installation_id: str | None = None
    account_id: uuid.UUID | None = None
    #: For center's batches: what center calls the key the files came by.
    name: str | None = None


#: What the door signs, before the key id and the key: the clients' app checks this signature
#: with the signing key built into it, so nobody between them can hand it another key (6.2).
INTAKE_KEY_CONTEXT = "saba-intake-key/1"
SEAL_ALGORITHM = "X25519-HKDF-SHA256-AES-256-GCM"


def intake_key_message(kid: str, public_key: str) -> bytes:
    return "\n".join((INTAKE_KEY_CONTEXT, kid, public_key)).encode("ascii")


def signed_intake_key(settings: Any) -> dict[str, str]:
    """The intake key's public half, its id, and the door's signature over both."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not settings.intake_public_key or not settings.signing_key:
        raise IntakeRefused(503, "UNAVAILABLE", "The hub cannot take files now.")
    signer = Ed25519PrivateKey.from_private_bytes(secret_key(settings.signing_key))
    message = intake_key_message(settings.intake_kid, settings.intake_public_key)
    return {
        "kid": settings.intake_kid,
        "alg": SEAL_ALGORITHM,
        "public_key": settings.intake_public_key,
        "signature": b64(signer.sign(message)),
    }


def manifest_hash(files: list[FileIn]) -> str:
    """The manifest's own fingerprint: its files, in order, written one way."""
    canonical = json.dumps(
        [[file.name, file.size, file.sha256] for file in files], separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def default_limits() -> dict[str, int]:
    """The hub's own limits, read when asked (a test may change one)."""
    return {
        "files_per_batch": MAX_FILES,
        "bytes_per_batch": MAX_BATCH_BYTES,
        "batches_per_day": BATCHES_PER_DAY,
        "batches_per_day_per_computer": BATCHES_PER_DAY_PER_COMPUTER,
        "open_batches_per_computer": MAX_OPEN_BATCHES,
    }


def clean_limits(raw: Any) -> dict[str, int]:
    """A client's own limits as staff set them: known names, whole numbers from 1 to the
    ceiling. Anything else is dropped, never trusted."""
    out: dict[str, int] = {}
    if not isinstance(raw, dict):
        return out
    for name, ceiling in CEILINGS.items():
        value = raw.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= ceiling:
            out[name] = value
    return out


def limits_of(db: Session, tenant: uuid.UUID) -> dict[str, int]:
    """The limits this client works under: the hub's, with what staff changed over them."""
    own = db.execute(
        text("select limits from tenants where tenant_id = :tenant"), {"tenant": tenant}
    ).scalar_one_or_none()
    return {**default_limits(), **clean_limits(own)}


def raise_alert(
    db: Session, *, kind: str, tenant: uuid.UUID | None, installation: str | None, message: str
) -> None:
    """An alert for staff, kept even when the request that raised it is refused. A plain insert:
    a client's transaction may add one about itself and read none back (h007)."""
    db.execute(
        text(
            "insert into alerts (kind, tenant_id, installation_id, message) "
            "values (:kind, :tenant, :installation, :message)"
        ),
        {"kind": kind, "tenant": tenant, "installation": installation, "message": message[:300]},
    )
    db.commit()


def _over(db: Session, sender: Sender, status: int, code: str, message: str) -> IntakeRefused:
    """A limit that refused a client: an alert for staff, and the one sentence for the app."""
    db.rollback()
    as_tenant(db, sender.tenant)
    raise_alert(
        db,
        kind="limit." + code.lower(),
        tenant=sender.tenant,
        installation=sender.installation_id,
        message=message,
    )
    return IntakeRefused(status, code, message)


def sender_of(database: HubDatabase, claims: ProgramClaims) -> Sender:
    """The sender a program is. A client's: its token's tenant, its computer, its person. The
    team's (D235): the house, its computer, its person -- the hub says whose a team computer's
    files are, never the token, which names no tenant at all."""
    if claims.kind == "client" and claims.tenant:
        return Sender(
            tenant=uuid.UUID(claims.tenant),
            installation_id=claims.installation_id,
            account_id=claims.account_id,
        )
    if claims.kind == "team" and not claims.tenant:
        from app.hub.house import house_of

        tenant, status = house_of(database)
        if status != "active":
            raise IntakeRefused(403, "SUSPENDED", "The team's own store is suspended at the hub.")
        return Sender(
            tenant=tenant,
            source="team",
            installation_id=claims.installation_id,
            account_id=claims.account_id,
        )
    raise IntakeRefused(403, "FORBIDDEN", "This program sends no account files.")


def _batch(
    db: Session,
    batch_id: uuid.UUID,
    *,
    sender: Sender | None = None,
    lock: bool = False,
    writing: bool = False,
) -> IntakeBatch:
    found = db.get(IntakeBatch, batch_id, with_for_update=lock)
    # Another client's batch is as invisible as one never sent (row-level security). Every team
    # computer sends for the one house, so there the computer is asked as well: a desktop
    # reads, adds to and lets go only the batches it sent itself.
    if found is None or not _its_own(found, sender, writing=writing):
        raise IntakeRefused(404, "NOT_FOUND", "There is no such batch.")
    return found


def _its_own(batch: IntakeBatch, sender: Sender | None, *, writing: bool = False) -> bool:
    if sender is None:
        return True
    if sender.source == "team":
        return batch.source == "team" and batch.installation_id == sender.installation_id
    # A client's program reads what center handed over for that client (D226), and center
    # what the client's program sent. Neither adds to, commits or lets go the other's batch:
    # center deletes its own copy on the strength of a batch being whole.
    return not writing or batch.source == sender.source


# ------------------------------------------------------------------ the steps, in a transaction each


def open_batch(
    db: Session, sender: Sender, body: BatchIn, store: IntakeStore
) -> tuple[dict[str, Any], bool]:
    """The batch, made -- or found, when the same id comes with the same manifest. True when
    it is new."""
    tenant = sender.tenant
    as_tenant(db, tenant)
    fingerprint = manifest_hash(body.files)
    existing = db.get(IntakeBatch, body.batch_id)
    if existing is not None:
        if existing.manifest_hash != fingerprint or not _its_own(existing, sender, writing=True):
            raise IntakeRefused(
                409, "CONFLICT", "That batch id was used for another delivery: make a new one."
            )
        return status_of(db, existing), False
    total = sum(file.size for file in body.files)
    limits = limits_of(db, tenant)
    if len(body.files) > limits["files_per_batch"]:
        raise _over(
            db,
            sender,
            413,
            "TOO_MANY_FILES",
            f"A batch is at most {limits['files_per_batch']} files for this client: send two.",
        )
    if total > limits["bytes_per_batch"]:
        raise _over(
            db,
            sender,
            413,
            "TOO_LARGE",
            f"A batch is at most {limits['bytes_per_batch'] // 1024**2} MiB for this client: "
            "send two.",
        )
    # A computer's own count is of that computer's batches. Center has no computer: what it
    # hands over is counted against the client, and against the batches it has open for them.
    from_a_computer = sender.installation_id is not None
    today = db.execute(
        text(
            "select count(*) as client, "
            "count(*) filter (where installation_id = :installation) as computer "
            "from intake_batches where created_at >= now() - interval '1 day'"
        ),
        {"installation": sender.installation_id},
    ).one()
    if today.client >= limits["batches_per_day"]:
        raise _over(
            db,
            sender,
            429,
            "DAILY_LIMIT",
            f"This client has sent {limits['batches_per_day']} batches in a day, the most it may.",
        )
    if from_a_computer and today.computer >= limits["batches_per_day_per_computer"]:
        raise _over(
            db,
            sender,
            429,
            "DAILY_LIMIT",
            f"This computer has sent {limits['batches_per_day_per_computer']} batches in a day, "
            "the most it may.",
        )
    mine = (
        IntakeBatch.installation_id == sender.installation_id
        if from_a_computer
        else IntakeBatch.source == sender.source
    )
    open_now = db.scalar(
        select(func.count()).select_from(IntakeBatch).where(mine, IntakeBatch.state == "open")
    )
    if (open_now or 0) >= limits["open_batches_per_computer"]:
        whose = "This computer" if from_a_computer else "This client"
        raise IntakeRefused(
            429,
            "TOO_MANY_OPEN",
            f"{whose} has {limits['open_batches_per_computer']} batches open: finish or "
            "let one go first.",
        )
    batch = IntakeBatch(
        batch_id=body.batch_id,
        tenant_id=tenant,
        installation_id=sender.installation_id,
        account_id=sender.account_id,
        source=sender.source,
        sender=sender.name,
        note=body.note,
        file_count=len(body.files),
        total_bytes=total,
        manifest_hash=fingerprint,
    )
    db.add(batch)
    try:
        db.flush()
    except IntegrityError:
        # The id is taken -- by another client's batch this one cannot see.
        raise IntakeRefused(
            409, "CONFLICT", "That batch id was used for another delivery: make a new one."
        ) from None
    db.execute(
        insert(IntakeFile),
        [
            {
                "batch_id": body.batch_id,
                "position": position,
                "tenant_id": tenant,
                "name": file.name,
                "size": file.size,
                "sha256": file.sha256,
                # An empty file has nothing to send: it is there already.
                "received": 0,
                "state": "received" if file.size == 0 else "pending",
            }
            for position, file in enumerate(body.files)
        ],
    )
    store.staging(tenant, body.batch_id).mkdir(parents=True, exist_ok=True)
    for position, file in enumerate(body.files):
        if file.size == 0:
            store.piece_file(tenant, body.batch_id, position).touch()
    return status_of(db, batch), True


def _file(db: Session, batch_id: uuid.UUID, position: int, *, lock: bool = False) -> IntakeFile:
    stmt = select(IntakeFile).where(
        IntakeFile.batch_id == batch_id, IntakeFile.position == position
    )
    if lock:
        stmt = stmt.with_for_update()
    found = db.scalar(stmt)
    if found is None:
        raise IntakeRefused(404, "NOT_FOUND", "There is no such file in this batch.")
    return found


def file_state(row: IntakeFile) -> dict[str, Any]:
    return {
        "position": row.position,
        "size": int(row.size),
        "received": int(row.size) if row.state != "pending" else int(row.received),
        "state": row.state,
        "reason": row.reason,
    }


def parse_range(header: str | None, length: int) -> tuple[int, int, int]:
    """``Content-Range: bytes start-end/total`` -- the piece's place in its file, checked
    against the body's own length."""
    match = _RANGE.match((header or "").strip())
    if match is None:
        raise IntakeRefused(
            400, "BAD_RANGE", "Send each piece with Content-Range: bytes start-end/total."
        )
    start, end, total = (int(part) for part in match.groups())
    if end < start or end >= total or end - start + 1 != length:
        raise IntakeRefused(400, "BAD_RANGE", "The piece's Content-Range does not match its body.")
    if length > MAX_PIECE_BYTES:
        raise IntakeRefused(
            413, "TOO_LARGE", f"A piece is at most {MAX_PIECE_BYTES // 1024**2} MiB."
        )
    return start, end, total


def put_piece(
    db: Session,
    sender: Sender,
    batch_id: uuid.UUID,
    position: int,
    span: tuple[int, int, int],
    body: bytes,
    store: IntakeStore,
) -> dict[str, Any]:
    """A piece of a file, kept where it belongs -- once."""
    tenant = sender.tenant
    as_tenant(db, tenant)
    batch = _batch(db, batch_id, sender=sender, writing=True)
    if batch.state != "open":
        raise IntakeRefused(409, "NOT_OPEN", "This batch is committed: nothing more can be added.")
    row = _file(db, batch_id, position, lock=True)
    start, end, total = span
    if total != row.size:
        raise IntakeRefused(400, "BAD_RANGE", "The piece names a size the manifest did not.")
    if row.state != "pending":
        return file_state(row)  # every byte is here already
    if end < row.received:
        return file_state(row)  # a piece sent again
    if start != row.received:
        raise IntakeRefused(
            409,
            "OUT_OF_ORDER",
            f"The hub has {row.received} bytes of this file: send from there.",
            received=int(row.received),
        )
    path = store.piece_file(tenant, batch_id, position)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "r+b" if path.exists() else "wb") as handle:
        handle.truncate(start)  # nothing past what the database says was kept
        handle.seek(start)
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    row.received = start + len(body)
    if row.received == row.size:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != row.sha256:
            path.unlink(missing_ok=True)
            row.received = 0
            row.reason = "The file did not match its SHA-256: send it again."
            db.flush()
            raise IntakeRefused(
                422, "CHECKSUM", "The file did not match its SHA-256: send it again.", received=0
            )
        row.state = "received"
        row.reason = None
    db.flush()
    return file_state(row)


def commit_batch(db: Session, sender: Sender, batch_id: uuid.UUID) -> dict[str, Any]:
    """Every file there: the batch is received, and waits for the worker. Once."""
    as_tenant(db, sender.tenant)
    batch = _batch(db, batch_id, sender=sender, lock=True, writing=True)
    if batch.state != "open":
        return status_of(db, batch)
    missing = db.scalars(
        select(IntakeFile.position)
        .where(IntakeFile.batch_id == batch_id, IntakeFile.state == "pending")
        .order_by(IntakeFile.position)
        .limit(50)
    ).all()
    if missing:
        waiting = db.scalar(
            select(func.count())
            .select_from(IntakeFile)
            .where(IntakeFile.batch_id == batch_id, IntakeFile.state == "pending")
        )
        raise IntakeRefused(
            409,
            "INCOMPLETE",
            f"{waiting} file(s) have not all arrived: send them, then commit.",
            missing=list(missing),
            waiting=int(waiting or 0),
        )
    # The time first: asking for it flushes, and a batch received with no time is refused.
    now = db.scalar(select(func.now()))
    batch.state = "received"
    batch.committed_at = now
    db.flush()
    return status_of(db, batch)


def abandon_batch(
    db: Session, sender: Sender, batch_id: uuid.UUID, store: IntakeStore
) -> dict[str, Any]:
    """An open batch, let go: its files gone from the hub, its row kept as *failed*."""
    tenant = sender.tenant
    as_tenant(db, tenant)
    batch = _batch(db, batch_id, sender=sender, lock=True, writing=True)
    if batch.state != "open":
        raise IntakeRefused(409, "NOT_OPEN", "Only an open batch can be let go.")
    now = db.scalar(select(func.now()))
    batch.state = "failed"
    batch.committed_at = now
    batch.finished_at = now
    batch.error = "Let go by the app before it was committed."
    db.flush()
    folder = store.staging(tenant, batch_id)
    if folder.is_dir():
        for piece in folder.iterdir():
            piece.unlink(missing_ok=True)
        folder.rmdir()
    return status_of(db, batch)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def status_of(db: Session, batch: IntakeBatch) -> dict[str, Any]:
    """Where a batch is: its state, its files by state, and the ones that did not go well."""
    counts = dict(
        db.execute(
            select(IntakeFile.state, func.count())
            .where(IntakeFile.batch_id == batch.batch_id)
            .group_by(IntakeFile.state)
        ).all()
    )
    problems = db.scalars(
        select(IntakeFile)
        .where(
            IntakeFile.batch_id == batch.batch_id,
            IntakeFile.state.in_(("rejected", "quarantined")),
        )
        .order_by(IntakeFile.position)
        .limit(PROBLEMS_LISTED)
    ).all()
    return {
        "batch_id": str(batch.batch_id),
        "state": batch.state,
        "note": batch.note,
        "file_count": int(batch.file_count),
        "total_bytes": int(batch.total_bytes),
        "files": {
            state: int(counts.get(state, 0)) for state in ("pending", *_FINISHED_FILE_STATES)
        },
        "accounts": {
            "accepted": int(batch.accepted),
            "duplicate": int(batch.duplicate),
            "rejected": int(batch.rejected),
            "quarantined": int(batch.quarantined),
        },
        "problems": [
            {"position": row.position, "name": row.name, "state": row.state, "reason": row.reason}
            for row in problems
        ],
        "created_at": _iso(batch.created_at),
        "committed_at": _iso(batch.committed_at),
        "finished_at": _iso(batch.finished_at),
        "error": batch.error,
    }


def read_batch(db: Session, sender: Sender, batch_id: uuid.UUID) -> dict[str, Any]:
    as_tenant(db, sender.tenant)
    return status_of(db, _batch(db, batch_id, sender=sender))


def read_file(db: Session, sender: Sender, batch_id: uuid.UUID, position: int) -> dict[str, Any]:
    """How far the hub got with one file: where to go on from after a dropped line."""
    as_tenant(db, sender.tenant)
    _batch(db, batch_id, sender=sender)
    return file_state(_file(db, batch_id, position))


def list_batches(db: Session, sender: Sender, limit: int) -> list[dict[str, Any]]:
    as_tenant(db, sender.tenant)
    asked = select(IntakeBatch)
    if sender.source == "team":
        asked = asked.where(
            IntakeBatch.source == "team", IntakeBatch.installation_id == sender.installation_id
        )
    rows = db.scalars(asked.order_by(IntakeBatch.created_at.desc()).limit(limit)).all()
    return [status_of(db, row) for row in rows]


# ------------------------------------------------------------------ the routes


def _state(request: Request) -> Any:
    return request.app.state.hub


def _database(request: Request) -> HubDatabase:
    database = _state(request).database
    store = _state(request).intake
    if database is None or store is None:
        raise IntakeRefused(503, "UNAVAILABLE", "The hub cannot take files now.")
    return database


def _store(request: Request) -> IntakeStore:
    store: IntakeStore | None = _state(request).intake
    assert store is not None  # _database refused already
    return store


def router_for(require_scope: Any, require_any_scope: Any) -> APIRouter:
    """The intake routes, with the hub's own scope checks (`main.require_scope`)."""
    router = APIRouter(prefix=INTAKE_PREFIX)
    may_send = require_scope("hub:intake")
    may_read = require_any_scope("hub:intake", "hub:intake.read")

    @router.get("/key")
    def get_intake_key(
        request: Request, response: Response, _: ProgramClaims = Depends(may_send)
    ) -> dict[str, str]:
        """What a client's program seals its files to (D189), signed by the door."""
        answer = signed_intake_key(_state(request).settings)
        response.headers.update(_NO_STORE)
        return answer

    @router.post("/batches", status_code=201)
    def post_batch(
        body: BatchIn,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_send),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer, new = open_batch(
                db, sender_of(_database(request), caller), body, _store(request)
            )
            db.commit()
        response.status_code = 201 if new else 200
        response.headers.update(_NO_STORE)
        return answer

    @router.put("/batches/{batch_id}/files/{position}")
    async def put_file_piece(
        batch_id: uuid.UUID,
        position: int,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_send),
    ) -> dict[str, Any]:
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
        database, store = _database(request), _store(request)

        def work() -> dict[str, Any]:
            # A team computer's sender reads the house: that too is off the event loop.
            sender = sender_of(database, caller)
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

    @router.get("/batches/{batch_id}/files/{position}")
    def get_file_piece(
        batch_id: uuid.UUID,
        position: int,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_read),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer = read_file(db, sender_of(_database(request), caller), batch_id, position)
        response.headers.update(_NO_STORE)
        return answer

    @router.post("/batches/{batch_id}/commit")
    def post_commit(
        batch_id: uuid.UUID,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_send),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer = commit_batch(db, sender_of(_database(request), caller), batch_id)
            db.commit()
        response.headers.update(_NO_STORE)
        return answer

    @router.post("/batches/{batch_id}/abandon")
    def post_abandon(
        batch_id: uuid.UUID,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_send),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer = abandon_batch(
                db, sender_of(_database(request), caller), batch_id, _store(request)
            )
            db.commit()
        response.headers.update(_NO_STORE)
        return answer

    @router.get("/batches/{batch_id}")
    def get_batch(
        batch_id: uuid.UUID,
        request: Request,
        response: Response,
        caller: ProgramClaims = Depends(may_read),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer = read_batch(db, sender_of(_database(request), caller), batch_id)
        response.headers.update(_NO_STORE)
        return answer

    @router.get("/batches")
    def get_batches(
        request: Request,
        response: Response,
        limit: int = Query(default=20, ge=1, le=100),
        caller: ProgramClaims = Depends(may_read),
    ) -> dict[str, Any]:
        database = _database(request)
        with database.session() as db:
            answer = list_batches(db, sender_of(_database(request), caller), limit)
        response.headers.update(_NO_STORE)
        return {"batches": answer}

    return router


__all__ = [
    "INTAKE_PREFIX",
    "IntakeRefused",
    "IntakeStore",
    "Sender",
    "manifest_hash",
    "router_for",
]
