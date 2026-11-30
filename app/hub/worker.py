"""The worker (H-21, H-22, D223): opens each delivered file, judges it, keeps what is an account.

`python -m app.hub worker` -- a process of its own, in a container of its own (`hub-worker`): no
network but the hub's database's, a read-only root filesystem, a memory and process limit. It is
the **only** process that holds the intake private key, and it holds the master key that wraps
every account's data key and the blind-index key.

For each batch a client committed (oldest first, taken with ``FOR UPDATE SKIP LOCKED`` so a
second worker would take another), file by file, each in a transaction of its own:

1. the sealed file is opened with the intake key it names, and its bundle read (D189); a file
   that does not open, or is not a bundle, is **rejected** with the reason;
2. the bundle is judged by the importer's rules (`account_checks.judge`): **rejected**,
   **quarantined** (kept, for a person to look at) or an account;
3. a kept bundle is encrypted under a fresh data key (AES-256-GCM) and written to the file store;
   the data key is wrapped by the master key; the number is sealed; its **blind index** goes in
   with it -- and the database's unique index on that index refuses a number already in the hub,
   whoever's it was: the file is then a **duplicate**, and its copy is deleted;
4. the delivered file is deleted from the intake volume.

At the end the batch's totals are written and it is *done*. A worker stopped in the middle
leaves a batch *processing*; the next start gives it back (one worker at stage 1, D193), and
the files already judged are not judged again.

Everything here runs **as staff** (D188): the worker writes every client's accounts. It is the
hub's own process, not a person's read; nothing it does shows a client's files to anyone.
"""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import structlog
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.hub.account_checks import judge
from app.hub.config import HubSettings, get_hub_settings
from app.hub.db import HubDatabase, as_staff
from app.hub.intake import IntakeStore
from app.hub.models import Account, IntakeBatch, IntakeFile
from app.hub.sealing import (
    MasterKey,
    SealError,
    blind_index,
    encrypt_file,
    secret_key,
    unbundle,
    unseal,
    x25519_private,
)

log = structlog.get_logger(__name__)

#: How long an idle worker waits before it looks again.
POLL_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class WorkerKeys:
    intake: dict[str, X25519PrivateKey]
    master: MasterKey
    blind: bytes

    @classmethod
    def from_settings(cls, settings: HubSettings) -> WorkerKeys:
        needed = {
            "SABA_HUB_INTAKE_PRIVATE_KEY": settings.intake_private_key,
            "SABA_HUB_MASTER_KEY": settings.master_key,
            "SABA_HUB_BLIND_KEY": settings.blind_key,
        }
        missing = [name for name, value in needed.items() if not value]
        if missing:
            raise SystemExit(f"the worker needs {', '.join(missing)}")
        assert settings.intake_private_key and settings.master_key and settings.blind_key
        return cls(
            intake={settings.intake_kid: x25519_private(settings.intake_private_key)},
            master=MasterKey(settings.master_key_id, secret_key(settings.master_key)),
            blind=secret_key(settings.blind_key),
        )


@dataclass(frozen=True, slots=True)
class FileStore:
    """Where accounts' files are kept, ciphertext only: one folder per tenant (H-22)."""

    root: Path

    def path(self, tenant: uuid.UUID, account: uuid.UUID) -> Path:
        return self.root / str(tenant) / f"{account}.enc"

    def put(self, tenant: uuid.UUID, account: uuid.UUID, data: bytes) -> str:
        path = self.path(tenant, account)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with open(part, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(part, path)
        return f"{tenant}/{account}.enc"

    def remove(self, tenant: uuid.UUID, account: uuid.UUID) -> None:
        self.path(tenant, account).unlink(missing_ok=True)


def recover(database: HubDatabase) -> int:
    """Batches a stopped worker left *processing*, given back. Stage 1 runs one worker (D193)."""
    with database.session() as db:
        as_staff(db)
        result = db.execute(
            update(IntakeBatch).where(IntakeBatch.state == "processing").values(state="received")
        )
        db.commit()
    return int(result.rowcount or 0)


def claim(database: HubDatabase) -> tuple[uuid.UUID, uuid.UUID] | None:
    """The oldest committed batch, taken -- or None when there is none."""
    with database.session() as db:
        as_staff(db)
        row = db.execute(
            text(
                "select batch_id, tenant_id from intake_batches where state = 'received' "
                "order by committed_at, batch_id limit 1 for update skip locked"
            )
        ).first()
        if row is None:
            return None
        db.execute(
            update(IntakeBatch)
            .where(IntakeBatch.batch_id == row.batch_id)
            .values(state="processing")
        )
        db.commit()
        return row.batch_id, row.tenant_id


def _mark(
    database: HubDatabase,
    batch: uuid.UUID,
    position: int,
    state: str,
    reason: str | None,
    storage_key: str | None = None,
) -> None:
    with database.session() as db:
        as_staff(db)
        db.execute(
            update(IntakeFile)
            .where(IntakeFile.batch_id == batch, IntakeFile.position == position)
            .values(state=state, reason=reason, storage_key=storage_key)
        )
        db.commit()


def _sentence(error: SealError) -> str:
    said = str(error)
    return (said[:1].upper() + said[1:]).rstrip(".") + "."


#: Who assigned an account that a team computer imported and sent (D235): the import did.
ASSIGNED_BY_IMPORT = "import"


def process_file(
    database: HubDatabase,
    batch: uuid.UUID,
    tenant: uuid.UUID,
    position: int,
    intake: IntakeStore,
    files: FileStore,
    keys: WorkerKeys,
    *,
    holder: str | None = None,
) -> str:
    """One delivered file, judged and kept or not: its new state.

    ``holder`` is the team computer that sent it, for a batch a team computer sent (D235). That
    computer imported the account and has its session: the account is **its** from the moment
    the hub keeps it -- assigned to it, by the import -- so that nobody is handed a second copy
    of a session that is already in use on a desk.
    """
    staged = intake.piece_file(tenant, batch, position)
    try:
        sealed = staged.read_bytes()
    except FileNotFoundError:
        _mark(database, batch, position, "rejected", "The file was not found on the hub.")
        return "rejected"
    try:
        opened = unseal(sealed, keys.intake)
        parts = unbundle(opened)
        verdict = judge(parts)
    except SealError as error:
        _mark(database, batch, position, "rejected", _sentence(error))
        staged.unlink(missing_ok=True)
        return "rejected"
    except Exception:
        # One file the readers did not foresee is that file's refusal, not the batch's: it
        # failed the batch whole, the files after it stranded (the audit of 2026-11-30,
        # H-INTAKE-6).
        log.exception("hub.worker.file_unreadable", batch=str(batch), position=position)
        _mark(database, batch, position, "rejected", "The file could not be read as an account.")
        staged.unlink(missing_ok=True)
        return "rejected"
    if verdict.kind == "rejected" or verdict.phone is None:
        _mark(database, batch, position, "rejected", verdict.reason)
        staged.unlink(missing_ok=True)
        return "rejected"
    account = uuid.uuid4()
    stored, data_key = encrypt_file(opened, account=str(account))
    key = files.put(tenant, account, stored)
    with database.session() as db:
        as_staff(db)
        kept = db.execute(
            pg_insert(Account)
            .values(
                account_id=account,
                tenant_id=tenant,
                batch_id=batch,
                position=position,
                country=verdict.country,
                phone_tail=verdict.phone[-3:],
                phone_sealed=keys.master.seal_number(verdict.phone, account=str(account)),
                blind_index=blind_index(verdict.phone, keys.blind),
                state="quarantined" if verdict.kind == "quarantined" else "available",
                storage_key=key,
                wrapped_key=keys.master.wrap(data_key, account=str(account)),
                master_key_id=keys.master.key_id,
                **(
                    {
                        "assigned_installation": holder,
                        "assigned_at": func.now(),
                        "assigned_by": ASSIGNED_BY_IMPORT,
                    }
                    if holder
                    else {}
                ),
            )
            .on_conflict_do_nothing(index_elements=["blind_index"])
            .returning(Account.account_id)
        ).first()
        if kept is None:
            state, reason, where = "duplicate", "This number is already in the hub.", None
        elif verdict.kind == "quarantined":
            state, reason, where = "quarantined", verdict.reason, key
        else:
            state, reason, where = "accepted", None, key
        db.execute(
            update(IntakeFile)
            .where(IntakeFile.batch_id == batch, IntakeFile.position == position)
            .values(state=state, reason=reason, storage_key=where)
        )
        db.commit()
    if kept is None:
        files.remove(tenant, account)
    staged.unlink(missing_ok=True)
    return state


def finish(
    database: HubDatabase, batch: uuid.UUID, tenant: uuid.UUID, intake: IntakeStore
) -> dict[str, int]:
    """The batch's totals written, and the batch *done*."""
    with database.session() as db:
        as_staff(db)
        totals = _totals(db, batch)
        db.execute(
            update(IntakeBatch)
            .where(IntakeBatch.batch_id == batch)
            .values(state="done", finished_at=func.now(), **totals)
        )
        db.commit()
    folder = intake.staging(tenant, batch)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    return totals


def process(
    database: HubDatabase,
    batch: uuid.UUID,
    tenant: uuid.UUID,
    intake: IntakeStore,
    files: FileStore,
    keys: WorkerKeys,
) -> dict[str, int]:
    with database.session() as db:
        as_staff(db)
        waiting = db.scalars(
            select(IntakeFile.position)
            .where(IntakeFile.batch_id == batch, IntakeFile.state == "received")
            .order_by(IntakeFile.position)
        ).all()
        sent_by = db.execute(
            select(IntakeBatch.source, IntakeBatch.installation_id).where(
                IntakeBatch.batch_id == batch
            )
        ).one()
    holder = sent_by.installation_id if sent_by.source == "team" else None
    for position in waiting:
        process_file(database, batch, tenant, position, intake, files, keys, holder=holder)
    totals = finish(database, batch, tenant, intake)
    log.info("hub.worker.batch_done", batch=str(batch), **totals)
    return totals


def _totals(db: Session, batch: uuid.UUID) -> dict[str, int]:
    counts = dict(
        db.execute(
            select(IntakeFile.state, func.count())
            .where(IntakeFile.batch_id == batch)
            .group_by(IntakeFile.state)
        ).all()
    )
    return {
        name: int(counts.get(name, 0))
        for name in ("accepted", "duplicate", "rejected", "quarantined")
    }


def _failed(database: HubDatabase, batch: uuid.UUID, error: Exception) -> None:
    """The batch failed: with what its files came to before it did. Without them the
    accounts it had already kept were left out of every count (H-INTAKE-6)."""
    with database.session() as db:
        as_staff(db)
        db.execute(
            update(IntakeBatch)
            .where(IntakeBatch.batch_id == batch)
            .values(
                state="failed",
                finished_at=func.now(),
                error=f"The hub could not finish this batch ({type(error).__name__}).",
                **_totals(db, batch),
            )
        )
        db.commit()


def sweep(database: HubDatabase) -> int:
    """Leases past their expiry ended, their accounts to review (H-30): the worker's loop runs it
    between batches, so a silent computer's accounts go to review within seconds of the expiry.
    A failure here never stops the worker."""
    from app.hub.leases import expire_stale

    try:
        with database.session() as db:
            ended = expire_stale(db)
            db.commit()
    except Exception:
        log.exception("hub.worker.sweep_failed")
        return 0
    if ended:
        log.info("hub.worker.leases_expired", leases=ended)
    return ended


def anchor(database: HubDatabase) -> int:
    """Each finished day's anchor written, once (H-41). A failure here never stops the worker."""
    from app.hub.events import anchor_days

    try:
        with database.session() as db:
            added = anchor_days(db)
            db.commit()
    except Exception:
        log.exception("hub.worker.anchor_failed")
        return 0
    if added:
        log.info("hub.worker.days_anchored", days=added)
    return added


def deliver(database: HubDatabase, keys: WorkerKeys) -> int:
    """Leased accounts' data keys sealed to their holders' delivery keys (H-31): the worker alone
    holds the master key, so it alone can. A failure here never stops the worker."""
    from app.hub.delivery import wrap_pending

    try:
        with database.session() as db:
            done = wrap_pending(db, keys.master)
            db.commit()
    except Exception:
        log.exception("hub.worker.deliver_failed")
        return 0
    if done:
        log.info("hub.worker.keys_sealed_to_holders", leases=done)
    return done


def run(settings: HubSettings | None = None, *, once: bool = False) -> int:
    """Work until stopped -- or, ``once``, until nothing is waiting. The batches done."""
    settings = settings or get_hub_settings()
    if settings.database_url is None or settings.intake_dir is None or settings.files_dir is None:
        raise SystemExit(
            "the worker needs SABA_HUB_DATABASE_URL, SABA_HUB_INTAKE_DIR, SABA_HUB_FILES_DIR"
        )
    keys = WorkerKeys.from_settings(settings)
    database = HubDatabase(settings.database_url)
    intake, files = IntakeStore(settings.intake_dir), FileStore(settings.files_dir)
    given_back = recover(database)
    if given_back:
        log.info("hub.worker.recovered", batches=given_back)
    done = 0
    try:
        while True:
            sweep(database)
            deliver(database, keys)
            anchor(database)
            claimed = claim(database)
            if claimed is None:
                if once:
                    return done
                time.sleep(POLL_SECONDS)
                continue
            batch, tenant = claimed
            try:
                process(database, batch, tenant, intake, files, keys)
            except Exception as error:  # the batch fails; the worker goes on
                log.exception("hub.worker.batch_failed", batch=str(batch))
                _failed(database, batch, error)
            done += 1
    finally:
        database.dispose()


__all__ = [
    "FileStore",
    "WorkerKeys",
    "anchor",
    "claim",
    "deliver",
    "finish",
    "process",
    "process_file",
    "recover",
    "run",
    "sweep",
]
