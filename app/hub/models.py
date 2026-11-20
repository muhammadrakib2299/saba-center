"""The hub's tables (H-10), on a metadata of their own: nothing here is the desktop app's.

Only what the hub's foundations need so far. `tenants` is the first table that holds a client's
row, so the row-level security every later one inherits is proven on it (`db.py`, migration
h001); `proof_ids` is the DPoP replay store that every hub process shares (H-11);
`installations` (H-12, h002) each desktop program as the hub has met it; the event log and its
receipts, cursors and chain head (H-13, h003).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


class HubBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Tenant(HubBase):
    """One client (D188): the website account the client signed up with, which every token of
    theirs names in `ten`, until a client can be a company with several people."""

    __tablename__ = "tenants"

    tenant_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (CheckConstraint("status in ('active', 'suspended')", name="status_is_known"),)


class ProofId(HubBase):
    """A DPoP proof id seen lately, kept for as long as a proof bearing it could be accepted."""

    __tablename__ = "proof_ids"

    jti: Mapped[str] = mapped_column(String(128), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("char_length(jti) between 16 and 128", name="jti_is_an_id"),
        Index(None, "expires_at"),
    )


class Installation(HubBase):
    """One desktop program on one PC, as the hub has met it (H-12): the website's installation
    (`did`, D186), first recorded the first time it calls, then kept up to date -- the version it
    says it is, when it was last heard from, and the address it called from. A client's belongs
    to the client's tenant; the team's belongs to no tenant. Revoked is for good.

    Row-level security (h002): a tenant's transaction sees its own installations, a team
    transaction the team's (no tenant), a staff transaction all of them.
    """

    __tablename__ = "installations"

    installation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenants.tenant_id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    key_thumbprint: Mapped[str] = mapped_column(String(43), nullable=False)
    client_version: Mapped[str | None] = mapped_column(String(32))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_address: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(48))

    __table_args__ = (
        CheckConstraint("kind in ('client', 'team')", name="kind_is_known"),
        CheckConstraint(
            "(kind = 'client') = (tenant_id is not null)", name="a_client_has_a_tenant"
        ),
        CheckConstraint("key_thumbprint ~ '^[A-Za-z0-9_-]{43}$'", name="key_is_a_thumbprint"),
        CheckConstraint("state in ('active', 'revoked')", name="state_is_known"),
        CheckConstraint(
            "(state = 'revoked') = (revoked_at is not null)", name="revocation_is_complete"
        ),
        CheckConstraint(
            "(revoked_at is null) = (revoke_reason is null)", name="revocation_has_a_reason"
        ),
        Index(None, "tenant_id"),
    )


class EventReceipt(HubBase):
    """That an installation's event of this sequence number is kept (H-13, D191): the
    `(installation, sequence)` key a resend finds already there, so an event is kept once. A table
    of its own because a unique key on the partitioned log would have to include the month, and a
    resend across a month's end would then be kept twice."""

    __tablename__ = "event_receipts"

    installation_id: Mapped[str] = mapped_column(
        ForeignKey("installations.installation_id", ondelete="RESTRICT"), primary_key=True
    )
    sequence: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column()
    chain_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (CheckConstraint("sequence > 0", name="sequence_counts_from_one"),)


class DeviceCursor(HubBase):
    """The highest sequence an installation has had acknowledged with nothing missing before it
    (D191): what it may drop from its outbox."""

    __tablename__ = "device_cursors"

    installation_id: Mapped[str] = mapped_column(
        ForeignKey("installations.installation_id", ondelete="RESTRICT"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column()
    acked_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")

    __table_args__ = (CheckConstraint("acked_sequence >= 0", name="acked_is_not_negative"),)


class EventChainHead(HubBase):
    """The one row that says where the log's hash chain stands (D192): every append locks it,
    takes the last hash, and moves it on. Outside row-level security, so that a client's append
    can extend the one chain without seeing anybody else's events."""

    __tablename__ = "event_chain_head"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    last_chain_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("id = 1", name="there_is_one_head"),
        CheckConstraint("last_hash ~ '^[0-9a-f]{64}$'", name="last_hash_is_a_sha256"),
    )


class Event(HubBase):
    """One entry of the one central log (H-13, D192): what happened, to what, by which
    installation and member, for which tenant -- append-only, hash-chained to the entry before
    it, and partitioned by month (the migration makes the partitions; the model is the parent).
    """

    __tablename__ = "events"

    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    chain_seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column()
    installation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(128))
    data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("type ~ '^[a-z][a-z0-9_.]{1,63}$'", name="type_is_a_key"),
        CheckConstraint("sequence > 0", name="sequence_counts_from_one"),
        CheckConstraint(
            "hash ~ '^[0-9a-f]{64}$' and prev_hash ~ '^[0-9a-f]{64}$'", name="hashes_are_sha256"
        ),
        CheckConstraint("jsonb_typeof(data) = 'object'", name="data_is_an_object"),
        Index(None, "tenant_id", "recorded_at"),
        Index(None, "installation_id", "sequence"),
        {"postgresql_partition_by": "RANGE (recorded_at)"},
    )


class Revocation(HubBase):
    """A session or an installation the website ended (HB-15, H-12's "a revoked one refused"):
    sent by the website as a signed batch, kept here so the door refuses every token that names
    it from then on -- even an installation the hub has never met, whose token may still be live
    for a few minutes. Not a client's data (ids only), so no row-level security."""

    __tablename__ = "revocations"

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("kind in ('session', 'installation')", name="kind_is_known"),
        CheckConstraint("subject_id ~ '^[A-Za-z0-9_-]{1,64}$'", name="subject_is_an_id"),
        Index(None, "received_at"),
    )
