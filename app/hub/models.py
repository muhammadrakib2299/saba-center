"""The hub's tables (H-10), on a metadata of their own: nothing here is the desktop app's.

Only what the hub's foundations need so far. `tenants` is the first table that holds a client's
row, so the row-level security every later one inherits is proven on it (`db.py`, migration
h001); `proof_ids` is the DPoP replay store that every hub process shares (H-11);
`installations` (H-12, h002) each desktop program as the hub has met it; the event log and its
receipts, cursors and chain head (H-13, h003).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Text,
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
    theirs names in `ten`, until a client can be a company with several people.

    One tenant is no client: the **house** (`kind`, h013, D235), the team's own, which holds
    what a team member's desktop imports. Its id is made by the hub and is nobody's account."""

    __tablename__ = "tenants"

    tenant_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    #: This client's limits (H-24), over the hub's defaults: only what staff changed is here.
    limits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="client")

    __table_args__ = (
        CheckConstraint("status in ('active', 'suspended')", name="status_is_known"),
        CheckConstraint("jsonb_typeof(limits) = 'object'", name="limits_is_an_object"),
        CheckConstraint("kind in ('client', 'house')", name="kind_is_known"),
        # There is one house, or none yet.
        Index(
            "uq_tenants_one_house",
            "kind",
            unique=True,
            postgresql_where=text("kind = 'house'"),
        ),
    )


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
    #: H-31: the public half of the X25519 key a team installation receives files under.
    delivery_key: Mapped[str | None] = mapped_column(String(64))
    delivery_key_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("kind in ('client', 'team')", name="kind_is_known"),
        CheckConstraint(
            "delivery_key is null or delivery_key ~ '^[A-Za-z0-9_-]{43}$'",
            name="delivery_key_is_a_key",
        ),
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


class IntakeBatch(HubBase):
    """One delivery of account files from a client's program (H-20, D189, the spec's 6.2): the
    app's own batch id, whose it is, how many files and bytes it promised, where it is
    (`open` while its files arrive, `received` once committed, then the worker's `processing`,
    `done` or `failed`), and -- from the worker -- how its accounts came out.

    The same batch id sent twice with the same manifest is the same batch (`manifest_hash`); with
    another manifest it is refused. Under row-level security: a client sees its own, staff all.
    """

    __tablename__ = "intake_batches"

    batch_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.tenant_id", ondelete="RESTRICT"), nullable=False
    )
    #: The computer that sent it, and the person signed in there. Both are there for a batch
    #: a program sent -- a client's, or the team's -- and neither for one center handed over.
    installation_id: Mapped[str | None] = mapped_column(
        ForeignKey("installations.installation_id", ondelete="RESTRICT")
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column()
    #: Who sent it (h012, D234): `client`, the client's own program, signed in as them; or
    #: `center`, center's server, for files a client sent to center.sabamobela.com/upload with
    #: a key that staff tied to that client. `sender` is what center calls the key. Or
    #: `team` (h013, D235): a team member's desktop, sending what it imported, for the house.
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="client")
    sender: Mapped[str | None] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    note: Mapped[str | None] = mapped_column(String(200))
    file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    duplicate: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    rejected: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    quarantined: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        CheckConstraint(
            "state in ('open', 'received', 'processing', 'done', 'failed')",
            name="state_is_known",
        ),
        CheckConstraint("file_count between 1 and 100000", name="file_count_is_bounded"),
        CheckConstraint("total_bytes >= 0", name="total_bytes_is_a_size"),
        CheckConstraint(
            "accepted >= 0 and duplicate >= 0 and rejected >= 0 and quarantined >= 0",
            name="counts_are_counts",
        ),
        CheckConstraint("manifest_hash ~ '^[0-9a-f]{64}$'", name="manifest_hash_is_sha256"),
        CheckConstraint(
            "(state = 'open') = (committed_at is null)", name="committed_once_it_is_not_open"
        ),
        CheckConstraint("source in ('client', 'center', 'team')", name="source_is_known"),
        # A program's batch names the computer and the person; center's names neither, and says
        # which key it came by. Never half of one and half of the other.
        CheckConstraint(
            "(source in ('client', 'team')) "
            "= (installation_id is not null and account_id is not null)",
            name="a_programs_batch_names_its_computer",
        ),
        CheckConstraint(
            "(source = 'center') = (sender is not null)", name="centers_batch_names_its_key"
        ),
        Index(None, "tenant_id", "created_at"),
        Index(None, "installation_id", "state"),
        Index(None, "state", "committed_at"),
    )


class IntakeFile(HubBase):
    """One file of a batch, as its manifest promised it and as it arrived (H-20): its place in
    the manifest, the name the app gave it (an opaque name -- the app keeps the real one inside
    the sealed file, D189), its size and SHA-256, how many bytes have come so far, and its state:
    `pending`, `received`, then the worker's `accepted`, `duplicate`, `rejected` or `quarantined`
    with a reason. `storage_key` is where the file store keeps it (H-22)."""

    __tablename__ = "intake_files"

    batch_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    received: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    reason: Mapped[str | None] = mapped_column(String(200))
    storage_key: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        ForeignKeyConstraint(["batch_id"], ["intake_batches.batch_id"], ondelete="CASCADE"),
        CheckConstraint(
            "state in ('pending', 'received', 'accepted', 'duplicate', 'rejected', 'quarantined')",
            name="state_is_known",
        ),
        CheckConstraint("position >= 0", name="position_counts_from_zero"),
        CheckConstraint("size >= 0 and received >= 0 and received <= size", name="sizes_hold"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_is_sha256"),
        CheckConstraint("name ~ '^[A-Za-z0-9._-]{1,128}$'", name="name_is_plain"),
        Index(None, "tenant_id"),
        Index(None, "batch_id", "state"),
    )


class Account(HubBase):
    """An account the worker accepted from a client's batch (H-21, H-22, D223): whose it is,
    where it came from, its country, the last digits of its number -- the number itself only
    sealed under a key derived from the master key, and found by its blind index, unique across
    every client -- and where its files are kept, encrypted under a data key of their own that
    only the master key unwraps. Under row-level security: a client sees its own, staff all."""

    __tablename__ = "accounts"

    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.tenant_id", ondelete="RESTRICT"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("intake_batches.batch_id", ondelete="RESTRICT"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    country: Mapped[str | None] = mapped_column(String(2))
    phone_tail: Mapped[str] = mapped_column(String(4), nullable=False)
    phone_sealed: Mapped[str] = mapped_column(String(200), nullable=False)
    blind_index: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="available")
    storage_key: Mapped[str] = mapped_column(String(200), nullable=False)
    wrapped_key: Mapped[str] = mapped_column(String(200), nullable=False)
    master_key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    #: H-30: the team installation staff assigned it to, when and by whom (D190).
    assigned_installation: Mapped[str | None] = mapped_column(String(64))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_by: Mapped[str | None] = mapped_column(String(64))
    #: Why it is in review -- a lease that ran out, a result from a lease that had ended.
    review_reason: Mapped[str | None] = mapped_column(String(200))
    state_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "state in ('available', 'quarantined', 'leased', 'review', 'done', 'gone')",
            name="state_is_known",
        ),
        CheckConstraint("country is null or country ~ '^[A-Z]{2}$'", name="country_is_a_code"),
        CheckConstraint("phone_tail ~ '^[0-9]{1,4}$'", name="tail_is_digits"),
        CheckConstraint("blind_index ~ '^[0-9a-f]{64}$'", name="blind_index_is_an_hmac"),
        CheckConstraint(
            "(assigned_installation is null) = (assigned_at is null) "
            "and (assigned_installation is null) = (assigned_by is null)",
            name="assignment_says_when_and_who",
        ),
        Index(None, "blind_index", unique=True),
        Index(None, "tenant_id", "created_at"),
        Index(None, "state", "country"),
        Index(None, "batch_id"),
        Index(None, "assigned_installation", "state"),
    )


class Lease(HubBase):
    """One holder working one account (H-30, D190): the installation, its member and the
    session that asked; an expiry the heartbeat renews; a fencing number that grows with every
    lease. The database refuses a second live lease on an account. Under row-level security: a
    client sees the leases on its own accounts, staff all of them."""

    __tablename__ = "leases"

    lease_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.account_id", ondelete="RESTRICT"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.tenant_id", ondelete="RESTRICT"), nullable=False
    )
    installation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    fencing: Mapped[int] = mapped_column(BigInteger, Identity(always=False), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    renewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(String(48))
    outcome: Mapped[str | None] = mapped_column(String(16))
    #: H-31: the account's data key, sealed to the holder's delivery key; only while live.
    holder_key: Mapped[str | None] = mapped_column(Text)
    holder_key_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "holder_key is null or state = 'active'", name="holder_key_only_while_live"
        ),
        CheckConstraint(
            "state in ('active', 'released', 'completed', 'expired', 'revoked')",
            name="state_is_known",
        ),
        CheckConstraint("(state = 'active') = (ended_at is null)", name="ended_says_when"),
        CheckConstraint("outcome is null or outcome in ('done', 'gone')", name="outcome_is_known"),
        CheckConstraint("expires_at > granted_at", name="expires_after_grant"),
        Index(None, "fencing", unique=True),
        Index(
            "ix_leases_one_live_per_account",
            "account_id",
            unique=True,
            postgresql_where=text("state = 'active'"),
        ),
        Index(None, "installation_id", "state"),
        Index(None, "state", "expires_at"),
        Index(None, "session_id", "state"),
    )


class Alert(HubBase):
    """Something staff should know (H-24, H-34): a limit that refused a client, and later the
    monitoring's own (H-40). A client's request may raise one about itself; only staff read
    them, and mark them seen."""

    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column()
    installation_id: Mapped[str | None] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seen_by: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        CheckConstraint("kind ~ '^[a-z][a-z0-9_.]{1,31}$'", name="kind_is_a_key"),
        CheckConstraint("(seen_at is null) = (seen_by is null)", name="seen_has_a_who"),
        Index(None, "seen_at", "created_at"),
        Index(None, "tenant_id", "created_at"),
    )


class HubFlag(HubBase):
    """A switch staff throw at the hub (H-33): today ``fleet_stopped``, which has the door refuse
    every program until it is turned off. Who threw it, when and why. No tenant's data."""

    __tablename__ = "hub_flags"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    is_on: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    reason: Mapped[str | None] = mapped_column(String(300))
    set_by: Mapped[str | None] = mapped_column(String(64))
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (CheckConstraint("name ~ '^[a-z][a-z0-9_]{1,31}$'", name="name_is_a_key"),)


class ChainAnchor(HubBase):
    """The log's head at the end of one UTC day (H-41, D192): written once by the worker, never
    changed -- the hub's role may only add one -- and copied away by center."""

    __tablename__ = "chain_anchors"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    chain_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chain_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    made_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("chain_seq >= 0", name="seq_is_a_place"),
        CheckConstraint("chain_hash ~ '^[0-9a-f]{64}$'", name="hash_is_sha256"),
    )


class OfferMark(HubBase):
    """Which buyers a team computer has already offered or sold a number to (todo §29).

    Keyed by an HMAC of the normalised E.164 digits under the door's offer key — never the
    number in clear — and by the buyer's Telegram ``peer_id``, which is stable across every
    desktop regardless of local buyer keys. Team-only under row-level security.
    """

    __tablename__ = "offer_marks"

    number_index: Mapped[str] = mapped_column(String(64), primary_key=True)
    buyer_peer: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    installation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    buyer_key: Mapped[str] = mapped_column(String(64), nullable=False)
    buyer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    member_id: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    phone_tail: Mapped[str] = mapped_column(String(4), nullable=False)
    first_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint("number_index ~ '^[0-9a-f]{64}$'", name="index_is_hmac"),
        CheckConstraint(
            "outcome in ('offered', 'refused', 'duplicate', 'sold')",
            name="outcome_is_known",
        ),
        Index(None, "number_index"),
        Index(None, "last_at"),
    )
