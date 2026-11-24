"""Files delivered to the computer that holds the lease (H-31; the spec's 6.4, step 4).

The hub never sends a readable file, and never a key anybody else could use:

1. A team installation registers a **delivery key**: the public half of an X25519 key it made on
   its PC (``PUT /hub/v1/installations/me/delivery-key``). The call carries the installation's
   own DPoP proof, so the key is the installation's.
2. When it holds a lease, the **worker** -- the only process with the master key (D223) --
   unwraps the account's data key and seals it to that delivery key, with the intake's format
   (`sealing.seal`: X25519, HKDF-SHA256, AES-256-GCM), naming the delivery key by its id. It is
   kept on the lease (`holder_key`) only while the lease is live; ending the lease takes it away
   (the database refuses it on an ended lease).
3. The holder asks for the file (``GET /hub/v1/leases/{lease}/file``) and is given the stored
   ciphertext (`saba-file/1`: AES-256-GCM under the data key, the account's id as associated
   data) and the sealed data key. It opens the key with its private half, the file with the key.

So the door serves ciphertext it cannot open and a key sealed to somebody else; a copy of the
answer is useless anywhere but on that PC.
"""

from __future__ import annotations

import base64
import hashlib
import re
import uuid
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_staff
from app.hub.leases import LeaseRefused, lease_view
from app.hub.models import Account, Installation, Lease
from app.hub.sealing import MasterKey, SealError, _b64, b64, seal

FILE_FORMAT = "saba-file/1"
KEY_FORMAT = "saba-seal/1"
#: How long a holder waits before asking again for a file whose key is being wrapped.
RETRY_SECONDS = 2
_KEY = re.compile(r"^[A-Za-z0-9_-]{43}$")
_STORED = re.compile(r"^[0-9a-f-]{36}/[0-9a-f-]{36}\.enc$")


def delivery_key_id(public_key: str) -> str:
    """The name a sealed key gives the delivery key it was sealed to: the start of its hash."""
    return (
        base64.urlsafe_b64encode(hashlib.sha256(_b64(public_key)).digest()[:12])
        .decode()
        .rstrip("=")
    )


def _public(value: str) -> X25519PublicKey:
    if not _KEY.match(value):
        raise LeaseRefused(400, "BAD_KEY", "A delivery key is an X25519 public key, base64url.")
    raw = _b64(value)
    if len(raw) != 32 or raw == bytes(32):
        raise LeaseRefused(400, "BAD_KEY", "A delivery key is an X25519 public key, base64url.")
    return X25519PublicKey.from_public_bytes(raw)


def set_delivery_key(db: Session, claims: ProgramClaims, public_key: str) -> dict[str, Any]:
    """The calling team installation's delivery key, kept. A new one makes every key already
    wrapped for its live leases wrapped again, to the new one."""
    if claims.kind != "team":
        raise LeaseRefused(403, "FORBIDDEN", "Only the team's programs receive files.")
    _public(public_key)
    as_staff(db)
    installation = db.get(Installation, claims.installation_id)
    if installation is None or installation.kind != "team" or installation.state != "active":
        raise LeaseRefused(404, "NOT_FOUND", "This computer is not one the hub can send files to.")
    if installation.delivery_key != public_key:
        installation.delivery_key = public_key
        installation.delivery_key_at = db.scalar(select(text("now()")))
        db.execute(
            update(Lease)
            .where(Lease.installation_id == claims.installation_id, Lease.state == "active")
            .values(holder_key=None, holder_key_at=None)
        )
        db.flush()
    since = installation.delivery_key_at
    return {"key_id": delivery_key_id(public_key), "since": since.isoformat() if since else None}


def wrap_pending(db: Session, master: MasterKey, *, limit: int = 100) -> int:
    """The worker's step: each live lease whose holder has a delivery key and has no wrapped key
    yet, given one. How many. A data key the master key cannot open is left, and said."""
    as_staff(db)
    rows = db.execute(
        select(
            Lease.lease_id,
            Account.account_id,
            Account.wrapped_key,
            Account.master_key_id,
            Installation.delivery_key,
        )
        .join(Account, Account.account_id == Lease.account_id)
        .join(Installation, Installation.installation_id == Lease.installation_id)
        .where(
            Lease.state == "active",
            Lease.holder_key.is_(None),
            Installation.delivery_key.is_not(None),
        )
        .limit(limit)
        .with_for_update(of=Lease, skip_locked=True)
    ).all()
    done = 0
    for row in rows:
        if row.master_key_id != master.key_id:
            continue  # wrapped under another master key: a rotation's business, not this one's
        try:
            data_key = master.unwrap(row.wrapped_key, account=str(row.account_id))
        except SealError:
            continue
        sealed = seal(data_key, _public(row.delivery_key), delivery_key_id(row.delivery_key))
        db.execute(
            update(Lease)
            .where(Lease.lease_id == row.lease_id, Lease.state == "active")
            .values(holder_key=b64(sealed), holder_key_at=text("now()"))
        )
        done += 1
    return done


def file_for(
    db: Session, claims: ProgramClaims, lease_id: uuid.UUID, files_root: Path
) -> dict[str, Any]:
    """The leased account's file, as stored, and its data key sealed to the holder: for the
    holder of a live lease alone."""
    if claims.kind != "team":
        raise LeaseRefused(403, "FORBIDDEN", "Only the team's programs receive files.")
    as_staff(db)
    lease = db.scalar(
        select(Lease).where(
            Lease.lease_id == lease_id, Lease.installation_id == claims.installation_id
        )
    )
    if lease is None:
        raise LeaseRefused(404, "NOT_FOUND", "This computer holds no such lease.")
    now = db.scalar(select(text("now()")))
    if lease.state != "active" or lease.expires_at <= now:
        raise LeaseRefused(
            409,
            "LEASE_ENDED",
            "This lease has ended: the file is not sent.",
            lease=lease_view(lease),
        )
    if lease.holder_key is None:
        raise LeaseRefused(
            409,
            "PREPARING",
            "The file's key is being sealed to this computer: ask again in a moment.",
            retry_after=RETRY_SECONDS,
        )
    account = db.get(Account, lease.account_id)
    if account is None or not _STORED.match(account.storage_key):
        raise LeaseRefused(404, "NOT_FOUND", "The hub holds no file for this account.")
    path = files_root / account.storage_key
    try:
        stored = path.read_bytes()
    except OSError:
        raise LeaseRefused(404, "NOT_FOUND", "The hub holds no file for this account.") from None
    return {
        "lease_id": str(lease.lease_id),
        "account_id": str(lease.account_id),
        "fencing": int(lease.fencing),
        "format": FILE_FORMAT,
        "file": b64(stored),
        "key_format": KEY_FORMAT,
        "key": lease.holder_key,
    }


__all__ = ["delivery_key_id", "file_for", "set_delivery_key", "wrap_pending"]
